"""Unidades de trabajo compartidas por el modo secuencial y el concurrente (RNF-1.3).

Los dos modos llaman exactamente a estas funciones; solo cambia cómo se orquestan.
`procesar_empresa` está a nivel de módulo y recibe datos livianos para poder ejecutarse
en un ProcessPoolExecutor (RNF-2.4).
"""
import itertools
import logging
from collections import Counter

from canasta.models import Descarga, Reporte, ResultadoEmpresa, contador_etapa, total_descartes
from canasta.pipeline.escritor import Escritor
from canasta.pipeline.normalizacion import normalizar_lote
from canasta.pipeline.parsers import en_lotes, leer_datos, parsear_empresa
from canasta.zona import Zona

log = logging.getLogger(__name__)

# Todas las etapas, en el orden del recorrido (para mostrarlas siempre igual en los dos modos).
ETAPAS = ("descargas", "archivos", "sucursales", "lectura", "normalizacion", "escritura")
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
