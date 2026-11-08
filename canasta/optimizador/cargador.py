"""Cargador del optimizador: de la lista de compras en texto a una `Canasta` (RF-8.1, RF-8.2).

Es la única parte del optimizador que lee la base (RNF-1.5). Cada ítem se resuelve a un producto:
1. Palabras: la descripción del producto tiene que contener todas las palabras del ítem, ya
   normalizadas como en el matching (sin tildes ni relleno; "tomate" también encuentra "TOMATES").
2. Tamaño: si el ítem lo dice ("1 l", "500 g"), el producto tiene que tener ese tamaño.
3. Orden de preferencia, porque el que venden más cadenas suele ser un envasado de otra categoría:
   a. que la descripción empiece con las palabras del ítem, en orden ("tomate perita" es "TOMATE
      PERITA X KG", no "TOMATE PELADO PERITA ARCOR"); si no, al menos con la primera ("azucar" es
      "AZÚCAR LEDESMA", no "GASEOSA SIN AZÚCAR");
   b. que tenga las palabras escritas igual, no en plural ("papa" es "PAPA X KG", no "PAPAS FRITAS");
   c. el que venden más cadenas (RF-8.2), después el que está en más sucursales y, por último, el
      menor código (determinista).
Un producto unido a otros por el matching (tabla `equivalencia`) cuenta como su grupo entero: las
cadenas se cuentan sobre el grupo y el precio de cada sucursal es el más barato del grupo.
"""
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass

from canasta.models import Canasta, Comercio, ItemLista, ItemResuelto
from canasta.pipeline.matching import normalizar_texto
from canasta.pipeline.normalizacion import tamano_en_texto

_RE_CANTIDAD_ITEM = re.compile(r"^\s*(\d+)\s*[x×]\s*(.+)$", re.IGNORECASE)
_TOLERANCIA_TAMANO = 0.01   # "1 l" acepta 0,99 a 1,01 l (redondeos de las cadenas)


@dataclass(slots=True, frozen=True)
class _Producto:
    id: int
    codigo: str
    descripcion: str
    palabras: tuple[str, ...]     # descripción y marca normalizadas
    cantidad: float | None
    unidad: str | None
    grupo: str
    cadenas: int                  # del grupo entero
    sucursales: int


def leer_lista(texto: str) -> list[ItemLista]:
    """Un ítem por renglón, con cantidad opcional: "2 x leche entera 1 l". Saltea los renglones
    vacíos y los que empiezan con #."""
    items = []
    for renglon in texto.splitlines():
        renglon = renglon.strip()
        if not renglon or renglon.startswith("#"):
            continue
        if (m := _RE_CANTIDAD_ITEM.match(renglon)) and int(m.group(1)) > 0:
            items.append(ItemLista(m.group(2).strip(), int(m.group(1))))
        else:
            items.append(ItemLista(renglon, 1))
    return items


def _formas(palabra: str) -> set[str]:
    """La palabra y sus singulares posibles: "tomates" -> {tomates, tomate, tomat}."""
    formas = {palabra}
    if palabra.endswith("s") and len(palabra) > 3:
        formas.add(palabra[:-1])
        if palabra.endswith("es"):
            formas.add(palabra[:-2])
    return formas


def _productos(con: sqlite3.Connection) -> list[_Producto]:
    """Todos los productos con precio, con las cadenas y sucursales de su grupo."""
    filas = con.execute("""
        WITH g AS (
            SELECT pr.id, COALESCE(e.grupo, pr.codigo) AS grupo
            FROM producto pr LEFT JOIN equivalencia e ON e.codigo = pr.codigo),
        stats AS (
            SELECT g.grupo, COUNT(DISTINCT c.cadena) AS cadenas, COUNT(DISTINCT p.comercio_id) AS sucursales
            FROM precio p JOIN g ON g.id = p.producto_id JOIN comercio c ON c.id = p.comercio_id
            GROUP BY g.grupo)
        SELECT pr.id, pr.codigo, pr.descripcion, COALESCE(pr.marca, ''), pr.cantidad, pr.unidad,
               g.grupo, s.cadenas, s.sucursales
        FROM producto pr JOIN g ON g.id = pr.id JOIN stats s ON s.grupo = g.grupo
        ORDER BY pr.codigo""").fetchall()
    return [_Producto(f[0], f[1], f[2], tuple(normalizar_texto(f"{f[2]} {f[3]}").split()), *f[4:]) for f in filas]


def _indice(productos: list[_Producto]) -> dict[str, set[int]]:
    """Índice invertido: cada forma de cada palabra -> posiciones de los productos que la tienen.
    Así cada ítem se busca sin recorrer los ~37.000 productos."""
    indice: dict[str, set[int]] = defaultdict(set)
    for i, p in enumerate(productos):
        for palabra in p.palabras:
            for forma in _formas(palabra):
                indice[forma].add(i)
    return indice


def _elegir(item: ItemLista, productos: list[_Producto], indice: dict[str, set[int]]) -> _Producto | None:
    palabras = normalizar_texto(item.texto).split()
    if not palabras:
        return None
    posiciones = set.intersection(*(set().union(*(indice.get(f, set()) for f in _formas(w))) for w in palabras))
    tamano = tamano_en_texto(item.texto)
    candidatos = [
        p for p in (productos[i] for i in posiciones)
        if tamano is None or (p.unidad == tamano[1] and p.cantidad is not None
                              and abs(p.cantidad - tamano[0]) <= _TOLERANCIA_TAMANO * tamano[0])
    ]
    if not candidatos:
        return None
    return min(candidatos, key=lambda p: (-_comienzo(palabras, p.palabras), not set(palabras) <= set(p.palabras),
                                          -p.cadenas, -p.sucursales, p.codigo))


def _comienzo(palabras: list[str], descripcion: tuple[str, ...]) -> int:
    """2 si la descripción empieza con todas las palabras del ítem en orden, 1 si solo con la
    primera, 0 si no (se aceptan plurales)."""
    iguales = 0
    for palabra, otra in zip(palabras, descripcion):
        if not _formas(palabra) & _formas(otra):
            break
        iguales += 1
    return 2 if iguales == len(palabras) else 1 if iguales else 0


def resolver(con: sqlite3.Connection, items: list[ItemLista]) -> tuple[list[ItemResuelto], list[ItemLista]]:
    """Resuelve cada ítem a un producto. Devuelve los resueltos y los no encontrados (RF-8.2)."""
    productos = _productos(con)
    indice = _indice(productos)
    resueltos, no_encontrados = [], []
    for item in items:
        if (p := _elegir(item, productos, indice)) is None:
            no_encontrados.append(item)
        else:
            resueltos.append(ItemResuelto(item, p.codigo, p.descripcion, p.cantidad, p.unidad))
    return resueltos, no_encontrados


def cargar_canasta(con: sqlite3.Connection, items: list[ItemLista]) -> Canasta:
    """Resuelve la lista y arma la matriz de precios: por ítem y sucursal, el precio efectivo más
    barato del grupo en la fecha más reciente. Solo entran las sucursales que venden algún ítem."""
    resueltos, no_encontrados = resolver(con, items)
    precios: dict[tuple[int, str], float] = {}
    for i, r in enumerate(resueltos):
        # Los productos del grupo (o solo este, si no está en ninguno), por los índices de la base.
        grupo = con.execute("SELECT COALESCE((SELECT grupo FROM equivalencia WHERE codigo = ?1), ?1)",
                            (r.codigo,)).fetchone()[0]
        filas = con.execute("""
            SELECT p.producto_id, p.comercio_id, p.fecha, COALESCE(p.precio_promo, p.precio_lista)
            FROM precio p JOIN producto pr ON pr.id = p.producto_id
            WHERE pr.codigo = ?1 OR pr.codigo IN (SELECT codigo FROM equivalencia WHERE grupo = ?1)
            ORDER BY p.fecha""", (grupo,)).fetchall()
        ultimos = {(producto, comercio): precio for producto, comercio, _, precio in filas}   # gana la última fecha
        for (_, comercio), precio in ultimos.items():
            if (i, comercio) not in precios or precio < precios[i, comercio]:
                precios[i, comercio] = precio
    ids = sorted({c for _, c in precios})
    sucursales = [Comercio(*f) for f in con.execute(
        f"SELECT id, cadena, nombre, direccion, localidad, provincia, lat, lon FROM comercio "
        f"WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids)] if ids else []
    matriz = [[precios.get((i, s.id)) for s in sucursales] for i in range(len(resueltos))]
    return Canasta(resueltos, sucursales, matriz, no_encontrados)
