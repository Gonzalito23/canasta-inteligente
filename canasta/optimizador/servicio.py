"""Puntos de entrada del optimizador para las interfaces (RNF-1.6): la CLI y la web llaman a
`optimizar_lista` con el texto de la lista y muestran el mismo resultado; la web, además, optimiza
los productos elegidos de sus sugerencias con `optimizar_productos`."""
import sqlite3

from canasta.config import COSTO_FIJO, K_COMERCIOS, M_CANDIDATAS, N_PROCESOS, PENALIZACION
from canasta.models import ResultadoOptimizacion
from canasta.optimizador.cargador import IndiceProductos, cargar_canasta, cargar_productos, leer_lista
from canasta.optimizador.optimizador import optimizar


def optimizar_lista(
    con: sqlite3.Connection,
    texto: str,
    k: int = K_COMERCIOS,
    m: int = M_CANDIDATAS,
    costo_fijo: float = COSTO_FIJO,
    penalizacion: float | None = PENALIZACION,
    procesos: int = N_PROCESOS,
    indice: IndiceProductos | None = None,
) -> ResultadoOptimizacion:
    """Lee la lista, la resuelve contra la base y devuelve la mejor forma de comprarla. La web pasa
    su `indice` ya armado para no leer todos los productos en cada pedido."""
    return optimizar(cargar_canasta(con, leer_lista(texto), indice), k=k, m=m, costo_fijo=costo_fijo,
                     penalizacion=penalizacion, procesos=procesos)


def optimizar_productos(
    con: sqlite3.Connection,
    productos: list[tuple[str, int]],
    k: int = K_COMERCIOS,
    m: int = M_CANDIDATAS,
    costo_fijo: float = COSTO_FIJO,
    penalizacion: float | None = PENALIZACION,
    procesos: int = N_PROCESOS,
) -> ResultadoOptimizacion:
    """Lo mismo para productos ya elegidos por código (la web, desde las sugerencias), con su cantidad."""
    return optimizar(cargar_productos(con, productos), k=k, m=m, costo_fijo=costo_fijo,
                     penalizacion=penalizacion, procesos=procesos)
