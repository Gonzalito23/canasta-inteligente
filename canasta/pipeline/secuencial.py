"""Línea base secuencial: leer -> normalizar -> guardar, todo en un hilo.

Es la referencia contra la que se miden todas las versiones concurrentes (T5).
"""
import itertools
import time
from pathlib import Path

from canasta.config import DB_PATH, TAM_LOTE
from canasta.db.conexion import conectar, init_db
from canasta.models import Reporte
from canasta.pipeline.escritor import Escritor
from canasta.pipeline.normalizacion import normalizar_lote
from canasta.pipeline.parsers import en_lotes, iter_zips_internos, parsear_empresa
from canasta.zona import Zona

# Etapas por las que pasa cada fila de precio: lo que sale de una entra a la siguiente.
CADENA_FILAS = ("lectura", "normalizacion", "escritura")


def ejecutar(
    zip_path: Path,
    db_path: Path = DB_PATH,
    zona: Zona | None = None,
    limite: int | None = None,
    tam_lote: int = TAM_LOTE,
) -> Reporte:
    """Procesa un ZIP diario de SEPA. `limite` corta tras N filas en zona (para pruebas rápidas)."""
    init_db(db_path)
    con = conectar(db_path)
    escritor = Escritor(con)
    reporte = Reporte()
    t0 = time.perf_counter()
    try:
        for fecha, _nombre, datos in iter_zips_internos(zip_path):
            comercios, filas = parsear_empresa(fecha, datos, zona, reporte)
            if not comercios:
                continue
            escritor.guardar_comercios(comercios)
            if limite is not None:
                # islice pide exactamente las filas que faltan: no se lee ni se cuenta ninguna de más.
                filas = itertools.islice(filas, limite - reporte.etapa("lectura")["salidas"])
            for lote in en_lotes(filas, tam_lote):
                normalizadas, c_norm = normalizar_lote(lote)
                reporte.etapa("normalizacion").update(c_norm)
                reporte.etapa("escritura").update(escritor.guardar_lote(normalizadas))
            if limite is not None and reporte.etapa("lectura")["salidas"] >= limite:
                break
    finally:
        reporte.segundos = round(time.perf_counter() - t0, 2)
        con.close()
    return reporte


def verificar_conteo(reporte: Reporte) -> bool:
    """No se perdió nada: cada etapa cuadra y las filas pasan completas de una etapa a la siguiente."""
    return reporte.cuadra(CADENA_FILAS)
