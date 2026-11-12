"""Puntos de entrada del optimizador para las interfaces (RNF-1.6): la CLI y la web llaman a
`optimizar_lista` con el texto de la lista y muestran el mismo resultado; la web, además, optimiza
los productos elegidos de sus sugerencias con `optimizar_productos`.

Con una `Cercania` (dónde está quien compra y cuántas sucursales quiere), solo se compara en sus
sucursales más cercanas que quedan a `DISTANCIA_MAXIMA_KM` o menos: el optimizador es el mismo,
solo recibe menos candidatas."""
import sqlite3

from canasta.config import COSTO_FIJO, DISTANCIA_MAXIMA_KM, K_COMERCIOS, M_CANDIDATAS, N_PROCESOS, PENALIZACION
from canasta.consultas import sucursales_con_precios
from canasta.models import Canasta, Cercania, ResultadoOptimizacion, SinSucursalesCerca, SucursalCercana
from canasta.optimizador.cargador import IndiceProductos, cargar_canasta, cargar_productos, leer_lista
from canasta.optimizador.optimizador import optimizar
from canasta.zona import mas_cercanas


def optimizar_lista(
    con: sqlite3.Connection,
    texto: str,
    k: int = K_COMERCIOS,
    m: int = M_CANDIDATAS,
    costo_fijo: float = COSTO_FIJO,
    penalizacion: float | None = PENALIZACION,
    procesos: int = N_PROCESOS,
    indice: IndiceProductos | None = None,
    cercania: Cercania | None = None,
) -> ResultadoOptimizacion:
    """Lee la lista, la resuelve contra la base y devuelve la mejor forma de comprarla. La web pasa
    su `indice` ya armado para no leer todos los productos en cada pedido."""
    cercanas = _cercanas(con, cercania)
    canasta = cargar_canasta(con, leer_lista(texto), indice, _ids(cercanas))
    return _optimizar(canasta, cercanas, k=k, m=m, costo_fijo=costo_fijo, penalizacion=penalizacion,
                      procesos=procesos)


def optimizar_productos(
    con: sqlite3.Connection,
    productos: list[tuple[str, int]],
    k: int = K_COMERCIOS,
    m: int = M_CANDIDATAS,
    costo_fijo: float = COSTO_FIJO,
    penalizacion: float | None = PENALIZACION,
    procesos: int = N_PROCESOS,
    cercania: Cercania | None = None,
) -> ResultadoOptimizacion:
    """Lo mismo para productos ya elegidos por código (la web, desde las sugerencias), con su cantidad."""
    cercanas = _cercanas(con, cercania)
    canasta = cargar_productos(con, productos, _ids(cercanas))
    return _optimizar(canasta, cercanas, k=k, m=m, costo_fijo=costo_fijo, penalizacion=penalizacion,
                      procesos=procesos)


def _cercanas(con: sqlite3.Connection, cercania: Cercania | None) -> list[SucursalCercana] | None:
    """Las sucursales más cercanas a quien compra, o None si no pasó su ubicación (= todas). Si no
    hay ninguna a la distancia máxima, lo dice: es lo que pasa si el navegador ubica mal."""
    if cercania is None:
        return None
    cercanas = mas_cercanas(sucursales_con_precios(con), cercania.lat, cercania.lon, cercania.cantidad)
    if not cercanas:
        raise SinSucursalesCerca(f"No hay sucursales a menos de {DISTANCIA_MAXIMA_KM:g} km de tu ubicación.")
    return cercanas


def _ids(cercanas: list[SucursalCercana] | None) -> set[str] | None:
    return None if cercanas is None else {s.comercio.id for s in cercanas}


def _optimizar(canasta: Canasta, cercanas: list[SucursalCercana] | None, **opciones) -> ResultadoOptimizacion:
    """Optimiza y anota en el resultado en qué sucursales cercanas se comparó."""
    if cercanas is not None and canasta.items and not canasta.sucursales:
        n = len(cercanas)
        quien = "Tu sucursal más cercana no vende" if n == 1 else f"Ninguna de tus {n} sucursales más cercanas vende"
        raise ValueError(f"{quien} estos productos: probá con más sucursales.")
    resultado = optimizar(canasta, **opciones)
    resultado.cercanas = cercanas or []
    return resultado
