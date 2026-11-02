"""Etapa 4: escritor único. Es el único que toca SQLite; hace UPSERT para que reejecutar no duplique."""
import sqlite3
from collections import Counter

from canasta.models import Comercio, FilaNormalizada, contador_etapa

_SQL_COMERCIO = """
INSERT INTO comercio (id, cadena, nombre, direccion, localidad, provincia, lat, lon)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    cadena=excluded.cadena, nombre=excluded.nombre, direccion=excluded.direccion,
    localidad=excluded.localidad, provincia=excluded.provincia, lat=excluded.lat, lon=excluded.lon
"""

_SQL_PRODUCTO = """
INSERT INTO producto (codigo, ean, descripcion, marca, cantidad, unidad)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(codigo) DO UPDATE SET codigo=excluded.codigo
RETURNING id
"""

_SQL_PRECIO = """
INSERT INTO precio (producto_id, comercio_id, precio_lista, precio_promo, fecha)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(producto_id, comercio_id, fecha) DO UPDATE SET
    precio_lista=excluded.precio_lista, precio_promo=excluded.precio_promo
"""


class Escritor:
    def __init__(self, con: sqlite3.Connection):
        self.con = con
        self._ids: dict[str, int] = {}   # codigo -> producto.id (evita una consulta por fila)

    def guardar_comercios(self, comercios: list[Comercio]) -> None:
        self.con.executemany(_SQL_COMERCIO, [
            (c.id, c.cadena, c.nombre, c.direccion, c.localidad, c.provincia, c.lat, c.lon)
            for c in comercios
        ])
        self.con.commit()

    def guardar_lote(self, lote: list[FilaNormalizada]) -> Counter:
        """Guarda un lote y devuelve el contador de la etapa "escritura"."""
        precios = []
        for f in lote:
            pid = self._ids.get(f.codigo)
            if pid is None:
                # El primer comercio que informa el producto define su descripción.
                pid = self.con.execute(
                    _SQL_PRODUCTO, (f.codigo, f.ean, f.descripcion, f.marca, f.cantidad, f.unidad)
                ).fetchone()[0]
                self._ids[f.codigo] = pid
            precios.append((pid, f.comercio_id, f.precio_lista, f.precio_promo, f.fecha))
        self.con.executemany(_SQL_PRECIO, precios)
        self.con.commit()
        return contador_etapa(entradas=len(lote), salidas=len(precios))
