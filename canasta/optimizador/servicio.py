"""Punto de entrada único del optimizador para las interfaces (RNF-1.6): la CLI y la web llaman a
`optimizar_lista` con el texto de la lista y muestran el mismo resultado."""
import sqlite3

from canasta.config import COSTO_FIJO, K_COMERCIOS, M_CANDIDATAS, N_PROCESOS, PENALIZACION
from canasta.models import ResultadoOptimizacion
from canasta.optimizador.cargador import cargar_canasta, leer_lista
from canasta.optimizador.optimizador import optimizar


def optimizar_lista(
    con: sqlite3.Connection,
    texto: str,
    k: int = K_COMERCIOS,
    m: int = M_CANDIDATAS,
    costo_fijo: float = COSTO_FIJO,
    penalizacion: float | None = PENALIZACION,
    procesos: int = N_PROCESOS,
) -> ResultadoOptimizacion:
    """Lee la lista, la resuelve contra la base y devuelve la mejor forma de comprarla."""
    return optimizar(cargar_canasta(con, leer_lista(texto)), k=k, m=m, costo_fijo=costo_fijo,
                     penalizacion=penalizacion, procesos=procesos)
