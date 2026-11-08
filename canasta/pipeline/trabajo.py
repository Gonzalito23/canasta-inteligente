"""Unidades de trabajo compartidas por el modo secuencial y el concurrente (RNF-1.3).

Los dos modos llaman exactamente a estas funciones; solo cambia cómo se orquestan.
`procesar_empresa` está a nivel de módulo y recibe datos livianos para poder ejecutarse
en un ProcessPoolExecutor (RNF-2.4).
"""
import itertools
import logging
import sqlite3
from collections import Counter

from canasta.consultas import productos_para_matching
from canasta.models import (
    Descarga, ProductoMatching, Reporte, ResultadoEmpresa, Vinculo, contador_etapa, total_descartes,
)
from canasta.pipeline import matching
from canasta.pipeline.escritor import Escritor
from canasta.pipeline.normalizacion import normalizar_lote
from canasta.pipeline.parsers import en_lotes, leer_datos, parsear_empresa
from canasta.zona import Zona

log = logging.getLogger(__name__)

# Todas las etapas, en el orden del recorrido (para mostrarlas siempre igual en los dos modos).
ETAPAS = ("descargas", "archivos", "sucursales", "lectura", "normalizacion", "escritura", "matching")
# Etapas por las que pasa cada fila de precio: lo que sale de una entra a la siguiente.
CADENA_FILAS = ("lectura", "normalizacion", "escritura")
# Etapas por las que pasa cada ZIP de empresa cuando la fuente es un servidor.
CADENA_ARCHIVOS = ("descargas", "archivos")


def procesar_empresa(
    descarga: Descarga, zona: Zona | None, tam_lote: int, limite: int | None = None
) -> ResultadoEmpresa:
    """Parsea, filtra por zona y normaliza una empresa. Trabajo de CPU: corre en un proceso del pool.

    `limite` corta tras N filas en zona (solo lo usa el modo secuencial, para pruebas rápidas).
    """
    reporte = Reporte()
    comercios, filas = parsear_empresa(descarga.fecha, leer_datos(descarga), zona, reporte)
    if limite is not None:
        filas = itertools.islice(filas, max(limite, 0))   # pide exactamente las filas que faltan
    lotes = []
    for lote in en_lotes(filas, tam_lote):
        normalizadas, contador = normalizar_lote(lote)
        reporte.etapa("normalizacion").update(contador)
        lotes.append(normalizadas)
    return ResultadoEmpresa(comercios, lotes, reporte)


def escribir_resultado(escritor: Escritor, resultado: ResultadoEmpresa) -> Counter:
    """Guarda las sucursales y los lotes de una empresa, entera o nada (ver `Escritor.empresa`).
    Devuelve el contador de "escritura"."""
    contador = contador_etapa()
    with escritor.empresa():
        if resultado.comercios:
            escritor.guardar_comercios(resultado.comercios)
        for lote in resultado.lotes:
            contador.update(escritor.guardar_lote(lote))
    return contador


def leer_para_matching(con: sqlite3.Connection) -> list[ProductoMatching]:
    """Todos los productos de la base, con la descripción y la marca ya normalizadas."""
    productos = [matching.preparar(p) for p in productos_para_matching(con)]
    log.info("Matching: inicio, %d productos (%d sin EAN)", len(productos), sum(p.ean is None for p in productos))
    return productos


def guardar_matching(escritor: Escritor, productos: list[ProductoMatching], resultados: list[list[Vinculo]]) -> Counter:
    """Arma los grupos con los vínculos de todos los chunks, los guarda y devuelve el contador de
    la etapa "matching". Los grupos no dependen de cómo se repartieron los chunks (RNF-2.5)."""
    equivalencias = matching.agrupar(productos, [v for vinculos in resultados for v in vinculos])
    escritor.guardar_equivalencias(equivalencias)
    log.info("Matching: fin, %d productos vinculados en %d grupos",
             len(equivalencias), len({e.grupo for e in equivalencias}))
    return matching.contar(productos, equivalencias)


def verificar_conteo(reporte: Reporte) -> bool:
    """No se perdió nada: cada etapa cuadra, las filas pasan completas de una etapa a la siguiente
    y, si hubo descargas, cada ZIP descargado llegó a procesarse."""
    if not reporte.cuadra(CADENA_FILAS):
        return False
    return "descargas" not in reporte.etapas or reporte.cuadra(CADENA_ARCHIVOS)


def registrar_reporte(reporte: Reporte, modo: str) -> None:
    """Deja en el log los contadores de cada etapa y el resultado de la verificación (RNF-9.5)."""
    for nombre in sorted(reporte.etapas, key=lambda e: ETAPAS.index(e) if e in ETAPAS else len(ETAPAS)):
        c = reporte.etapas[nombre]
        log.info("Etapa %s: entradas=%d salidas=%d descartes=%d",
                 nombre, c["entradas"], c["salidas"], total_descartes(c))
    if verificar_conteo(reporte):
        log.info("Ingesta %s terminada en %.2f s: conteo OK", modo, reporte.segundos)
    else:
        log.error("Ingesta %s terminada en %.2f s: el conteo no cuadra", modo, reporte.segundos)
