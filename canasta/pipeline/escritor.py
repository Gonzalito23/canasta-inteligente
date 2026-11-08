"""Etapa 4: escritor único. Es el único que toca SQLite; hace UPSERT para que reejecutar no duplique.

Transacciones agrupadas ("group commit"): los `guardar_*` no confirman; cada empresa se escribe
dentro de `empresa()` y se hace commit recién cuando se juntaron `filas_por_transaccion` filas.
Cada commit obliga a sincronizar el disco, y en un disco rígido eso cuesta del orden de medio
segundo: con un commit por lote o por empresa, el escritor único pasaba a ser el cuello de botella.
Una transacción solo contiene empresas completas, así que ninguna queda guardada a medias.
"""
import logging
import sqlite3
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager

from canasta.config import FILAS_POR_TRANSACCION
from canasta.models import Comercio, Equivalencia, FilaNormalizada, contador_etapa

log = logging.getLogger(__name__)

_SQL_COMERCIO = """
INSERT INTO comercio (id, cadena, nombre, direccion, localidad, provincia, lat, lon)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    cadena=excluded.cadena, nombre=excluded.nombre, direccion=excluded.direccion,
    localidad=excluded.localidad, provincia=excluded.provincia, lat=excluded.lat, lon=excluded.lon
"""

# Si dos cadenas informan el mismo producto con descripciones distintas, manda la sucursal de
# menor id. Así el resultado no depende del orden de llegada (RNF-2.5): en el modo concurrente
# las empresas se escriben en el orden en que terminan los procesos. Con "<=" la misma sucursal
# también actualiza: al reingestar, una corrección de la normalización llega a la base.
_SQL_PRODUCTO = """
INSERT INTO producto (codigo, ean, descripcion, marca, cantidad, unidad, origen)
VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(codigo) DO UPDATE SET
    descripcion=excluded.descripcion, marca=excluded.marca, cantidad=excluded.cantidad,
    unidad=excluded.unidad, origen=excluded.origen
WHERE producto.origen IS NULL OR excluded.origen <= producto.origen
RETURNING id, origen
"""

_SQL_PRECIO = """
INSERT INTO precio (producto_id, comercio_id, precio_lista, precio_promo, fecha)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(producto_id, comercio_id, fecha) DO UPDATE SET
    precio_lista=excluded.precio_lista, precio_promo=excluded.precio_promo
"""


class Escritor:
    def __init__(self, con: sqlite3.Connection, filas_por_transaccion: int = FILAS_POR_TRANSACCION):
        self.con = con
        self.filas_por_transaccion = filas_por_transaccion
        self._sin_confirmar = 0
        self._ids: dict[str, tuple[int, str]] = {}   # codigo -> (producto.id, origen); evita una consulta por fila

    @contextmanager
    def empresa(self) -> Iterator[None]:
        """Agrupa lo que se guarda de una empresa. Si algo falla se deshace la transacción en curso,
        que solo contiene empresas completas: ninguna queda guardada a medias."""
        try:
            yield
        except BaseException:
            self.con.rollback()
            self._ids.clear()       # el caché podría apuntar a filas deshechas por el rollback
            self._sin_confirmar = 0
            raise
        self.confirmar(forzar=False)

    def confirmar(self, forzar: bool = True) -> None:
        """Commit si se juntaron `filas_por_transaccion` filas (o siempre, con `forzar`).
        Quien termina de escribir llama a `confirmar()` antes de cerrar la conexión."""
        if forzar or self._sin_confirmar >= self.filas_por_transaccion:
            self.con.commit()
            log.debug("Commit de %d filas", self._sin_confirmar)
            self._sin_confirmar = 0

    def guardar_comercios(self, comercios: list[Comercio]) -> None:
        self.con.executemany(_SQL_COMERCIO, [
            (c.id, c.cadena, c.nombre, c.direccion, c.localidad, c.provincia, c.lat, c.lon)
            for c in comercios
        ])

    def guardar_lote(self, lote: list[FilaNormalizada]) -> Counter:
        """Guarda un lote y devuelve el contador de la etapa "escritura"."""
        precios = []
        for f in lote:
            conocido = self._ids.get(f.codigo)
            if conocido is None or f.comercio_id <= conocido[1]:
                fila = self.con.execute(
                    _SQL_PRODUCTO, (f.codigo, f.ean, f.descripcion, f.marca, f.cantidad, f.unidad, f.comercio_id)
                ).fetchone()
                if fila is None:   # ya existía con un origen menor: no se actualizó
                    fila = self.con.execute(
                        "SELECT id, origen FROM producto WHERE codigo = ?", (f.codigo,)).fetchone()
                conocido = self._ids[f.codigo] = (fila[0], fila[1])
            precios.append((conocido[0], f.comercio_id, f.precio_lista, f.precio_promo, f.fecha))
        self.con.executemany(_SQL_PRECIO, precios)
        self._sin_confirmar += len(precios)
        return contador_etapa(entradas=len(lote), salidas=len(precios))

    def guardar_equivalencias(self, equivalencias: list[Equivalencia]) -> None:
        """Reemplaza los grupos del matching por los recién calculados, en una sola transacción:
        se recalculan enteros en cada ingesta, así que reingestar no los duplica."""
        self.confirmar()
        with self.con:
            self.con.execute("DELETE FROM equivalencia")
            self.con.executemany("INSERT INTO equivalencia (codigo, grupo, similitud) VALUES (?, ?, ?)",
                                 [(e.codigo, e.grupo, e.similitud) for e in equivalencias])
