"""Optimizador: en qué sucursal, o combinación de hasta k, conviene comprar la lista (RF-8.3 a RF-8.7).

- Modo A: costo total de la lista en cada sucursal; cada unidad faltante suma una penalización.
- Modo B: se toman las M mejores sucursales del modo A y se evalúan todas sus combinaciones de
  1 a k. En cada una, cada ítem se compra donde es más barato y se suma un costo fijo por cada
  sucursal adicional.
- Desempate (RF-8.7): menor costo, luego menos sucursales, luego id de sucursal.

Todo es cálculo puro sobre una `Canasta` (sin base de datos). `evaluar_combinaciones` es la unidad
de trabajo que el modo paralelo reparte en chunks entre procesos (RF-8.5): como cada chunk devuelve
su mejor combinación con la clave completa, el mínimo de los chunks es exactamente el mínimo
secuencial, se repartan como se repartan.
"""
import itertools
import logging
import math
import multiprocessing
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from canasta.config import (
    COSTO_FIJO, INTENTOS_ARRANQUE_POOL, M_CANDIDATAS, MIN_TRABAJO_PARALELO, N_PROCESOS, PENALIZACION,
    TAM_CHUNK_OPTIMIZADOR,
)
from canasta.models import Canasta, CompraItem, OpcionCompra, ResultadoOptimizacion

log = logging.getLogger(__name__)

# Clave de orden de una opción: (costo redondeado al centavo, cantidad de sucursales, índices).
# Se redondea para que dos sumas iguales hechas en distinto orden empaten de verdad.
Clave = tuple[float, int, tuple[int, ...]]


def penalizaciones(canasta: Canasta, penalizacion: float | None = PENALIZACION) -> list[float]:
    """Penalización por unidad faltante de cada ítem: un monto fijo o, por defecto, el precio más
    caro de ese producto en la zona (RF-8.3), aunque solo se compare en algunas sucursales."""
    if penalizacion is not None:
        return [penalizacion] * len(canasta.items)
    if canasta.maximos:
        return list(canasta.maximos)
    return [max(p for p in fila if p is not None) for fila in canasta.precios]


def evaluar_combinaciones(
    combinaciones: Iterable[tuple[int, ...]],
    costos: tuple[tuple[float | None, ...], ...],
    faltantes: tuple[float, ...],
    costo_fijo: float,
) -> tuple[Clave, tuple[int, ...]] | None:
    """Unidad de trabajo del optimizador (RNF-1.3): la mejor de `combinaciones` y su clave.

    `costos[i][s]` es lo que cuesta el ítem i (ya multiplicado por su cantidad) en la sucursal s;
    `faltantes[i]`, lo que se suma si ninguna sucursal de la combinación lo vende."""
    mejor = None
    for combinacion in combinaciones:
        total = costo_fijo * (len(combinacion) - 1)
        for fila, falta in zip(costos, faltantes):
            precios = [fila[s] for s in combinacion if fila[s] is not None]
            total += min(precios) if precios else falta
        clave = (round(total, 2), len(combinacion), combinacion)
        if mejor is None or clave < mejor[0]:
            mejor = clave, combinacion
    return mejor


def _costos(canasta: Canasta, penalizacion: float | None) -> tuple[tuple, tuple]:
    """Precios y penalizaciones multiplicados por la cantidad de cada ítem, en tuplas (picklables)."""
    cantidades = [r.item.cantidad for r in canasta.items]
    costos = tuple(tuple(None if p is None else q * p for p in fila) for q, fila in zip(cantidades, canasta.precios))
    faltan = tuple(q * p for q, p in zip(cantidades, penalizaciones(canasta, penalizacion)))
    return costos, faltan


def combinaciones(candidatas: list[int], k: int) -> Iterable[tuple[int, ...]]:
    """Todas las combinaciones de 1 a k sucursales candidatas, con los índices en orden."""
    orden = sorted(candidatas)
    return itertools.chain.from_iterable(itertools.combinations(orden, n) for n in range(1, k + 1))


def contar_combinaciones(candidatas: int, k: int) -> int:
    """Cuántas combinaciones de 1 a k hay entre `candidatas` sucursales."""
    return sum(math.comb(candidatas, n) for n in range(1, k + 1))


def evaluar_en_paralelo(
    combinaciones_: Iterable[tuple[int, ...]], costos: tuple, faltan: tuple, costo_fijo: float,
    procesos: int, tam_chunk: int,
) -> tuple[Clave, tuple[int, ...]]:
    """Reparte las combinaciones en chunks de `tam_chunk` entre `procesos` procesos y se queda con
    la mejor de todas (RF-8.5). Si el pool no arranca (WinError 6 en Windows), lo vuelve a crear:
    el cálculo no tiene efectos, así que repetirlo da lo mismo."""
    chunks = list(itertools.batched(combinaciones_, tam_chunk))
    for intento in range(1, INTENTOS_ARRANQUE_POOL + 1):
        try:
            with ProcessPoolExecutor(max_workers=procesos, mp_context=multiprocessing.get_context("spawn")) as pool:
                mejores = list(pool.map(evaluar_combinaciones, chunks, itertools.repeat(costos),
                                        itertools.repeat(faltan), itertools.repeat(costo_fijo)))
            return min(mejores)
        except BrokenProcessPool:
            if intento == INTENTOS_ARRANQUE_POOL:
                raise
            log.warning("El pool del optimizador no arrancó (intento %d de %d): creo otro.",
                        intento, INTENTOS_ARRANQUE_POOL)
    raise AssertionError("inalcanzable")


def armar_opcion(canasta: Canasta, combinacion: tuple[int, ...], costos: tuple, faltan: tuple,
                 costo_fijo: float) -> OpcionCompra:
    """El detalle de una combinación: dónde se compra cada ítem (la más barata; ante empate, la de
    menor id) y el total."""
    detalle = []
    for i, r in enumerate(canasta.items):
        ofertas = [(costos[i][s], s) for s in combinacion if costos[i][s] is not None]
        if ofertas:
            subtotal, s = min(ofertas)
            detalle.append(CompraItem(r, canasta.sucursales[s].id, canasta.precios[i][s], subtotal))
        else:
            detalle.append(CompraItem(r, None, None, faltan[i]))
    total = sum(c.subtotal for c in detalle) + costo_fijo * (len(combinacion) - 1)
    return OpcionCompra(tuple(canasta.sucursales[s].id for s in combinacion), total, tuple(detalle))


def optimizar(
    canasta: Canasta,
    k: int = 1,
    m: int = M_CANDIDATAS,
    costo_fijo: float = COSTO_FIJO,
    penalizacion: float | None = PENALIZACION,
    procesos: int = N_PROCESOS,
    tam_chunk: int = TAM_CHUNK_OPTIMIZADOR,
    min_paralelo: int = MIN_TRABAJO_PARALELO,
) -> ResultadoOptimizacion:
    """Modo A sobre todas las sucursales y modo B con hasta `k` de las `m` mejores.

    El modo B se reparte entre `procesos` procesos si el trabajo (combinaciones x ítems) llega a
    `min_paralelo`; si no, se calcula acá. El resultado es el mismo de las dos formas (RF-8.5)."""
    if not canasta.items or not canasta.sucursales:
        raise ValueError("No se encontró ningún ítem de la lista en la base: probá con otras palabras "
                         "(por ejemplo, python -m canasta buscar leche).")
    if k < 1 or m < 1:
        raise ValueError("k y m tienen que ser al menos 1.")
    costos, faltan = _costos(canasta, penalizacion)
    unicas = sorted(evaluar_combinaciones([(s,)], costos, faltan, 0.0) for s in range(len(canasta.sucursales)))
    ranking = [armar_opcion(canasta, c, costos, faltan, 0.0) for _, c in unicas]
    candidatas = [c[0] for _, c in unicas[:m]]
    total = contar_combinaciones(len(candidatas), k)
    if procesos > 1 and total * len(canasta.items) >= min_paralelo:
        log.info("Optimizador: %d combinaciones en %d procesos, chunks de %d", total, procesos, tam_chunk)
        _, mejor = evaluar_en_paralelo(combinaciones(candidatas, k), costos, faltan, costo_fijo, procesos, tam_chunk)
    else:
        _, mejor = evaluar_combinaciones(combinaciones(candidatas, k), costos, faltan, costo_fijo)
    return ResultadoOptimizacion(
        mejor=armar_opcion(canasta, mejor, costos, faltan, costo_fijo),
        mejor_unica=ranking[0],
        ranking=ranking,
        no_encontrados=canasta.no_encontrados,
        sucursales=canasta.sucursales,
    )
