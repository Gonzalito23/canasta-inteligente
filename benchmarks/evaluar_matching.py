"""T22: precisión y recall del matching sobre una muestra etiquetada a mano (RF-5.4).

    python benchmarks/evaluar_matching.py generar   # arma tests/datos/muestra_matching.csv desde la base
    python benchmarks/evaluar_matching.py evaluar   # mide con la muestra ya etiquetada

La muestra son 100 productos sin EAN de la base, elegidos al azar (semilla fija), cada uno con su
candidato más parecido de otra cadena y del mismo tamaño. La columna `es_el_mismo` se completa a
mano con "si" o "no". Después, para cada par se pregunta al matching real (`vincular_lote`) si
los une: así se cuentan aciertos y errores y se calculan precisión y recall con varios umbrales.
El archivo trae todo lo que hace falta para evaluar, así los tests no dependen de la base (RNF-5.3).

Criterio de las etiquetas (RF-5.1 y RF-5.2: mismo producto, misma marca y mismo tamaño): "si" solo
cuando es el mismo producto (mismo corte, variedad y presentación: congelado, sin lactosa, light,
feteado, novillo o novillito cuentan) y de la misma marca. En lo fresco sin fabricante (verdura,
fruta, carne, pan del día) la marca de la cadena o de la carnicería no cuenta como marca. Dos marcas
de fabricante distintas, o dos marcas propias de cadenas distintas, son "no" aunque se reemplacen.
"""
import argparse
import csv
import random
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # para importar `canasta`

from rapidfuzz import fuzz  # noqa: E402

from canasta.config import DB_PATH, UMBRAL_SIMILITUD  # noqa: E402
from canasta.consultas import productos_para_matching  # noqa: E402
from canasta.db.conexion import conectar  # noqa: E402
from canasta.models import ProductoMatching  # noqa: E402
from canasta.pipeline.matching import preparar, vincular_lote  # noqa: E402

MUESTRA = Path(__file__).resolve().parent.parent / "tests" / "datos" / "muestra_matching.csv"
RESULTADOS = Path(__file__).resolve().parent / "resultados"
TAMANO_MUESTRA = 100
SEMILLA = 42
UMBRALES = (80, 85, 88, 90, 92, 95, 100)
_COLUMNAS = ("id", "descripcion_a", "marca_a", "empresas_a", "descripcion_b", "marca_b", "empresas_b",
             "cantidad", "unidad", "similitud", "es_el_mismo")


def generar_muestra(db_path: Path = DB_PATH, salida: Path = MUESTRA, n: int = TAMANO_MUESTRA,
                    semilla: int = SEMILLA) -> int:
    """Elige `n` productos sin EAN al azar y les busca el candidato más parecido (sin aplicar el
    umbral ni las reglas de marca: esas son justamente lo que se evalúa). Devuelve cuántos pares
    escribió. No pisa una muestra que ya tenga etiquetas."""
    if salida.exists() and any(f["es_el_mismo"].strip() for f in leer_muestra(salida)):
        raise SystemExit(f"{salida} ya tiene etiquetas: borralo a mano si querés generar otra muestra.")
    con = conectar(db_path)
    try:
        crudos = productos_para_matching(con)
    finally:
        con.close()
    preparados = {p.codigo: preparar(p) for p in crudos}
    bloques: dict[tuple, list[ProductoMatching]] = defaultdict(list)
    for p in crudos:
        if p.unidad and p.cantidad:
            bloques[p.unidad, round(p.cantidad, 3)].append(p)
    sin_ean = [p for p in crudos if p.ean is None and p.unidad and p.cantidad]
    random.Random(semilla).shuffle(sin_ean)
    filas = []
    for p in sin_ean:
        otros = [c for c in bloques[p.unidad, round(p.cantidad, 3)] if not c.empresas & p.empresas]
        if not otros:
            continue                     # nadie con quien compararlo: no aporta a la medición
        texto = preparados[p.codigo].descripcion
        similitud, mejor = max((fuzz.token_sort_ratio(texto, preparados[c.codigo].descripcion), c.codigo, c)
                               for c in otros)[0::2]
        filas.append({
            "id": len(filas) + 1, "descripcion_a": p.descripcion, "marca_a": p.marca,
            "empresas_a": "|".join(sorted(p.empresas)), "descripcion_b": mejor.descripcion,
            "marca_b": mejor.marca, "empresas_b": "|".join(sorted(mejor.empresas)),
            "cantidad": p.cantidad, "unidad": p.unidad, "similitud": round(similitud, 1), "es_el_mismo": "",
        })
        if len(filas) == n:
            break
    salida.parent.mkdir(parents=True, exist_ok=True)
    with salida.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=_COLUMNAS)
        w.writeheader()
        w.writerows(filas)
    return len(filas)


def leer_muestra(ruta: Path = MUESTRA) -> list[dict]:
    with ruta.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def predecir(fila: dict, umbral: float = UMBRAL_SIMILITUD) -> bool:
    """¿El matching real une este par? Se arma cada producto como lo vería la ingesta."""
    def producto(codigo: str, lado: str) -> ProductoMatching:
        return preparar(ProductoMatching(codigo, None, fila[f"descripcion_{lado}"], fila[f"marca_{lado}"],
                                         float(fila["cantidad"]), fila["unidad"],
                                         frozenset(fila[f"empresas_{lado}"].split("|"))))
    a, b = producto("A", "a"), producto("B", "b")
    return bool(vincular_lote([a], [a, b], umbral))


def evaluar(filas: list[dict], umbral: float = UMBRAL_SIMILITUD) -> dict:
    """Matriz de confusión, precisión y recall con las filas etiquetadas ("si"/"no")."""
    c = {"vp": 0, "fp": 0, "fn": 0, "vn": 0}
    for fila in filas:
        etiqueta = fila["es_el_mismo"].strip().lower()
        if etiqueta not in ("si", "sí", "no"):
            continue
        real, dice = etiqueta != "no", predecir(fila, umbral)
        c["vp" if real and dice else "fp" if dice else "fn" if real else "vn"] += 1
    precision = c["vp"] / (c["vp"] + c["fp"]) if c["vp"] + c["fp"] else 1.0
    recall = c["vp"] / (c["vp"] + c["fn"]) if c["vp"] + c["fn"] else 1.0
    return {"umbral": umbral, **c, "precision": round(precision, 3), "recall": round(recall, 3)}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="evaluar_matching")
    p.add_argument("accion", choices=["generar", "evaluar"])
    p.add_argument("--db", type=Path, default=DB_PATH)
    a = p.parse_args(argv)
    if a.accion == "generar":
        n = generar_muestra(a.db)
        print(f"Muestra con {n} pares en {MUESTRA}: completá la columna es_el_mismo con si o no.")
        return
    filas = leer_muestra()
    etiquetadas = sum(f["es_el_mismo"].strip() != "" for f in filas)
    if not etiquetadas:
        raise SystemExit(f"{MUESTRA} no tiene etiquetas todavía: completá la columna es_el_mismo con si o no.")
    resultados = [evaluar(filas, u) for u in UMBRALES]
    print(f"{etiquetadas} pares etiquetados\n{'umbral':>7} {'VP':>4} {'FP':>4} {'FN':>4} {'VN':>4} {'precisión':>10} {'recall':>7}")
    for r in resultados:
        print(f"{r['umbral']:>7} {r['vp']:>4} {r['fp']:>4} {r['fn']:>4} {r['vn']:>4} {r['precision']:>10} {r['recall']:>7}")
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    with (RESULTADOS / "matching_umbral.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(resultados[0]))
        w.writeheader()
        w.writerows(resultados)


if __name__ == "__main__":
    main()
