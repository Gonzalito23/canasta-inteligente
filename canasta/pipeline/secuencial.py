"""Línea base secuencial: descargar o leer -> procesar -> guardar, de a una empresa por vez.

Es la referencia contra la que se miden las versiones concurrentes (T5). Usa las mismas
unidades de trabajo que `coordinador.py` (RNF-1.3): solo cambia que nada se superpone.
"""
import logging
import time
from collections.abc import Iterator
from pathlib import Path

from canasta.config import DB_PATH, TAM_LOTE, ConfigDescargas
from canasta.db.conexion import conectar, init_db
from canasta.models import Descarga, Fuente, Reporte
from canasta.pipeline.colectores import descargar_en_serie
from canasta.pipeline.escritor import Escritor
from canasta.pipeline.parsers import listar_archivo
from canasta.pipeline.trabajo import escribir_resultado, procesar_empresa, registrar_reporte
from canasta.zona import Zona

log = logging.getLogger(__name__)


def _descargas(fuente: Fuente, reporte: Reporte, cfg: ConfigDescargas) -> Iterator[Descarga]:
    if fuente.tipo == "archivo":
        return iter(listar_archivo(fuente.ubicacion))
    return descargar_en_serie(fuente.ubicacion, reporte, cfg)


def ejecutar(
    fuente: Fuente,
    db_path: Path = DB_PATH,
    zona: Zona | None = None,
    limite: int | None = None,
    tam_lote: int = TAM_LOTE,
    descargas: ConfigDescargas = ConfigDescargas(),
) -> Reporte:
    """Ingesta secuencial. `limite` corta tras N filas en zona (para pruebas rápidas)."""
    init_db(db_path)
    con = conectar(db_path)
    escritor = Escritor(con)
    reporte = Reporte()
    log.info("Ingesta secuencial: inicio, fuente %s %s", fuente.tipo, fuente.ubicacion)
    t0 = time.perf_counter()
    try:
        for descarga in _descargas(fuente, reporte, descargas):
            restante = None if limite is None else limite - reporte.etapa("lectura")["salidas"]
            resultado = procesar_empresa(descarga, zona, tam_lote, restante)
            reporte.sumar(resultado.reporte)
            reporte.etapa("escritura").update(escribir_resultado(escritor, resultado))
            # Se corta después de procesar: no queda ninguna descarga hecha y sin procesar.
            if limite is not None and reporte.etapa("lectura")["salidas"] >= limite:
                break
    finally:
        escritor.confirmar()        # lo pendiente son siempre empresas completas
        reporte.segundos = round(time.perf_counter() - t0, 2)
        con.close()
    registrar_reporte(reporte, "secuencial")
    return reporte
