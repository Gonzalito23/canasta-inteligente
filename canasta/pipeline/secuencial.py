"""Línea base secuencial: leer -> normalizar -> guardar, todo en un hilo.

Es la referencia contra la que se miden todas las versiones concurrentes (T5).
"""
import time
from collections import Counter
from pathlib import Path

from canasta.config import DB_PATH, TAM_LOTE
from canasta.db.conexion import conectar, init_db
from canasta.pipeline.escritor import Escritor
from canasta.pipeline.normalizacion import normalizar_lote
from canasta.pipeline.parsers import en_lotes, iter_zips_internos, parsear_empresa
from canasta.zona import Zona


def ejecutar(
    zip_path: Path,
    db_path: Path = DB_PATH,
    zona: Zona | None = None,
    limite: int | None = None,
    tam_lote: int = TAM_LOTE,
) -> Counter:
    """Procesa un ZIP diario de SEPA. `limite` corta tras N filas en zona (para pruebas rápidas)."""
    init_db(db_path)
    con = conectar(db_path)
    escritor = Escritor(con)
    c: Counter = Counter()
    t0 = time.perf_counter()
    try:
        for fecha, nombre, datos in iter_zips_internos(zip_path):
            c["zips"] += 1
            comercios, filas = parsear_empresa(fecha, datos, zona, c)
            if not comercios:
                continue
            escritor.guardar_comercios(comercios)
            c["comercios"] += len(comercios)
            for lote in en_lotes(filas, tam_lote):
                if limite is not None:
                    lote = lote[: limite - c["en_zona"]]
                c["en_zona"] += len(lote)
                normalizadas, descartes = normalizar_lote(lote)
                c.update({f"descarte_{k}": v for k, v in descartes.items()})
                c["guardadas"] += escritor.guardar_lote(normalizadas)
                if limite is not None and c["en_zona"] >= limite:
                    return c
    finally:
        c["segundos"] = round(time.perf_counter() - t0, 2)
        con.close()
    return c


def verificar_conteo(c: Counter) -> bool:
    """Invariante: lo que entra a normalizar = guardado + descartado."""
    descartadas = sum(v for k, v in c.items() if k.startswith("descarte_"))
    return c["en_zona"] == c["guardadas"] + descartadas
