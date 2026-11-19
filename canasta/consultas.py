"""Consultas de lectura sobre la base, para explorar los datos desde la CLI y la web."""
import hashlib
import sqlite3
import unicodedata
from dataclasses import dataclass

from canasta.formato import presentacion
from canasta.models import Comercio, ProductoMatching


# La base guarda el historial (RF-6.3): el precio vigente de un producto en una sucursal es el de su
# fecha más reciente, como en el optimizador (armar_canasta). Así no se muestra un precio viejo como
# actual. Dos formas de la misma regla, según cuántos precios mira la consulta:
# - ULTIMO_PRECIO: condición para el alias `p` de la tabla precio, cuando ya se filtraron pocos
#   productos (una búsqueda): el índice único (producto, comercio, fecha) la resuelve al instante.
# - ULTIMAS_FECHAS: la fecha más reciente de cada producto y sucursal, de una pasada, para unir con
#   precio cuando se recorre la tabla entera (el índice de sugerencias): es más rápido que la condición.
ULTIMO_PRECIO = ("p.fecha = (SELECT MAX(q.fecha) FROM precio q "
                 "WHERE q.producto_id = p.producto_id AND q.comercio_id = p.comercio_id)")
ULTIMAS_FECHAS = "SELECT producto_id, comercio_id, MAX(fecha) AS fecha FROM precio GROUP BY producto_id, comercio_id"


@dataclass(slots=True)
class PrecioEnCadena:
    cadena: str
    sucursal: str
    precio: float          # el más barato de la cadena (promo si hay)


@dataclass(slots=True)
class ResultadoBusqueda:
    producto_id: int
    descripcion: str
    marca: str
    cantidad: float | None
    unidad: str | None
    minimo: float
    maximo: float
    cadenas: int
    detalle: list[PrecioEnCadena]

    @property
    def presentacion(self) -> str:
        return presentacion(self.cantidad, self.unidad)

    @property
    def por_unidad(self) -> float | None:
        return self.minimo / self.cantidad if self.cantidad else None


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def buscar(con: sqlite3.Connection, texto: str, limite: int = 15, cadena: str | None = None) -> list[ResultadoBusqueda]:
    """Productos cuya descripción o marca contiene todas las palabras de `texto`, con su precio
    vigente en cada sucursal (ULTIMO_PRECIO).

    Ordena por cantidad de cadenas que lo venden (los más comparables primero) y luego por precio.
    """
    palabras = _sin_tildes(texto).upper().split()
    if not palabras:
        return []
    where = " AND ".join("(pr.descripcion || ' ' || COALESCE(pr.marca, '')) LIKE ?" for _ in palabras)
    params: list = [f"%{p}%" for p in palabras]
    filtro_cadena = ""
    if cadena:
        filtro_cadena = "AND c.cadena LIKE ?"
        params.append(f"%{cadena}%")
    filas = con.execute(f"""
        SELECT pr.id, pr.descripcion, COALESCE(pr.marca, ''), pr.cantidad, pr.unidad,
               MIN(COALESCE(p.precio_promo, p.precio_lista)), MAX(COALESCE(p.precio_promo, p.precio_lista)),
               COUNT(DISTINCT c.cadena)
        FROM producto pr
        CROSS JOIN precio p ON p.producto_id = pr.id   -- CROSS: primero los productos con las palabras, después sus precios
        JOIN comercio c ON c.id = p.comercio_id
        WHERE {where} {filtro_cadena} AND {ULTIMO_PRECIO}
        GROUP BY pr.id
        ORDER BY COUNT(DISTINCT c.cadena) DESC, MIN(COALESCE(p.precio_promo, p.precio_lista))
        LIMIT ?""", (*params, limite)).fetchall()
    return [ResultadoBusqueda(*f, detalle=_detalle(con, f[0])) for f in filas]


def _detalle(con: sqlite3.Connection, producto_id: int) -> list[PrecioEnCadena]:
    """Por cada cadena, la sucursal más barata para ese producto (con su precio vigente)."""
    filas = con.execute(f"""
        SELECT cadena, nombre, precio FROM (
            SELECT c.cadena, c.nombre, COALESCE(p.precio_promo, p.precio_lista) AS precio,
                   ROW_NUMBER() OVER (PARTITION BY c.cadena
                                      ORDER BY COALESCE(p.precio_promo, p.precio_lista)) AS n
            FROM precio p JOIN comercio c ON c.id = p.comercio_id
            WHERE p.producto_id = ? AND {ULTIMO_PRECIO})
        WHERE n = 1 ORDER BY precio""", (producto_id,)).fetchall()
    return [PrecioEnCadena(*f) for f in filas]


def sucursales_con_precios(con: sqlite3.Connection) -> list[Comercio]:
    """Las sucursales que tienen algún precio cargado, ordenadas por id (el mapa de la web y la
    búsqueda de las más cercanas). Las que no informan precios no sirven para comparar."""
    filas = con.execute("""
        SELECT id, cadena, nombre, direccion, localidad, provincia, lat, lon FROM comercio
        WHERE id IN (SELECT DISTINCT comercio_id FROM precio) ORDER BY id""").fetchall()
    return [Comercio(*f) for f in filas]


def huella(con: sqlite3.Connection) -> str:
    """Hash del contenido de la base, sin ids internos ni orden de inserción.

    Dos ingestas de la misma entrada dan la misma huella aunque una sea secuencial y otra
    concurrente, o usen distinta cantidad de procesos (RNF-2.5, experimento E7).
    """
    h = hashlib.sha256()
    for sql in (
        "SELECT id, cadena, nombre, direccion, localidad, provincia, lat, lon FROM comercio ORDER BY id",
        "SELECT codigo, ean, descripcion, marca, cantidad, unidad, origen FROM producto ORDER BY codigo",
        """SELECT pr.codigo, p.comercio_id, p.fecha, p.precio_lista, p.precio_promo
           FROM precio p JOIN producto pr ON pr.id = p.producto_id ORDER BY 1, 2, 3""",
        "SELECT codigo, grupo, similitud FROM equivalencia ORDER BY codigo",
    ):
        for fila in con.execute(sql):
            h.update(repr(fila).encode())
    return h.hexdigest()


def productos_para_matching(con: sqlite3.Connection) -> list[ProductoMatching]:
    """Cada producto con las empresas (id_comercio) que lo venden, ordenados por código."""
    filas = con.execute("""
        SELECT pr.codigo, pr.ean, pr.descripcion, COALESCE(pr.marca, ''), pr.cantidad, pr.unidad,
               GROUP_CONCAT(DISTINCT substr(p.comercio_id, 1, instr(p.comercio_id, '-') - 1))
        FROM producto pr JOIN precio p ON p.producto_id = pr.id
        GROUP BY pr.id ORDER BY pr.codigo""").fetchall()
    return [ProductoMatching(*f[:6], frozenset(f[6].split(","))) for f in filas]


def resumen(con: sqlite3.Connection) -> dict:
    q = lambda sql: con.execute(sql).fetchall()
    return {
        "fechas": [r[0] for r in q("SELECT DISTINCT fecha FROM precio ORDER BY 1")],
        "sucursales": q("SELECT COUNT(*) FROM comercio")[0][0],
        "productos": q("SELECT COUNT(*) FROM producto")[0][0],
        "precios": q("SELECT COUNT(*) FROM precio")[0][0],
        "vinculados": q("SELECT COUNT(*), COUNT(DISTINCT grupo) FROM equivalencia")[0],
        "por_cadena": q("""
            SELECT c.cadena, COUNT(DISTINCT c.id), COUNT(DISTINCT p.producto_id), COUNT(*)
            FROM precio p JOIN comercio c ON c.id = p.comercio_id
            GROUP BY 1 ORDER BY 4 DESC"""),
    }
