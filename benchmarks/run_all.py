"""Regenera los experimentos: CSV y gráficos en benchmarks/resultados/ (RF-11.1, RNF-6.2).

    python benchmarks/run_all.py                       # todos, con 1 calentamiento y 5 repeticiones
    python benchmarks/run_all.py --experimentos E2,E4  # solo algunos
    python benchmarks/run_all.py --rapido              # versión corta para probar que funciona

Incluye E1 (T11), E2 a E4 (T17) y E5 a E7 (T20). E5 usa además el ZIP de SEPA más reciente de
data/raw, si hay uno. Duraciones aproximadas de la versión completa en la máquina de desarrollo:
E1 unas 3 horas (casi todo es el secuencial esperando la red), E2 unos 35 minutos, E3 unos 3,
E4 unos 7, E5 unos 10, E6 unos 4 y E7 unos 3.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # para importar `benchmarks` y `canasta`

from benchmarks import comun, e1_descargas, e2_matching, e4_optimizador, e5_pipeline  # noqa: E402
from canasta.config import DATA_DIR  # noqa: E402


def _e1(salida: Path, rapido: bool) -> None:
    if rapido:
        e1_descargas.correr(salida, endpoints=(50,), concurrencias=(4, 16, 64), repeticiones=2)
    else:
        e1_descargas.correr(salida)


def _e2(salida: Path, rapido: bool) -> None:
    if rapido:
        e2_matching.correr_e2(salida, filas=(5_000, 20_000), trabajadores=(1, 2, 4), repeticiones=2)
    else:
        e2_matching.correr_e2(salida)


def _e3(salida: Path, rapido: bool) -> None:
    if rapido:
        e2_matching.correr_e3(salida, filas=20_000, chunks=(100, 1_000, 10_000), procesos=4, repeticiones=2)
    else:
        e2_matching.correr_e3(salida)


def _e4(salida: Path, rapido: bool) -> None:
    if rapido:
        e4_optimizador.correr(salida, configuraciones=((20, 3),), items=(10,), procesos=(1, 2, 4), repeticiones=2)
    else:
        e4_optimizador.correr(salida)


def _zip_sepa() -> Path | None:
    """El ZIP de SEPA más reciente de data/raw (no se versiona: puede no estar)."""
    zips = sorted((DATA_DIR / "raw").glob("sepa_*.zip"), key=lambda p: p.stat().st_mtime)
    return zips[-1] if zips else None


def _e5(salida: Path, rapido: bool) -> None:
    if rapido:
        e5_pipeline.correr_e5(salida, endpoints=(30,), latencia_ms=50, productos=300, repeticiones=2)
    else:
        e5_pipeline.correr_e5(salida, archivo=_zip_sepa())


def _e6(salida: Path, rapido: bool) -> None:
    if rapido:
        e5_pipeline.correr_e6(salida, endpoints=100, productos=1_000, repeticiones=2)
    else:
        e5_pipeline.correr_e6(salida)


def _e7(salida: Path, rapido: bool) -> None:
    if rapido:
        e5_pipeline.correr_e7(salida, procesos=(1, 2, 4), endpoints=30, productos=300, repeticiones=2)
    else:
        e5_pipeline.correr_e7(salida)


EXPERIMENTOS = {"E1": _e1, "E2": _e2, "E3": _e3, "E4": _e4, "E5": _e5, "E6": _e6, "E7": _e7}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="run_all")
    p.add_argument("--rapido", action="store_true", help="pocos datos y 2 repeticiones (unos minutos en total)")
    p.add_argument("--experimentos", default=",".join(EXPERIMENTOS),
                   help=f"cuáles correr, separados por coma (por defecto, todos: {','.join(EXPERIMENTOS)})")
    p.add_argument("--salida", type=Path, default=comun.RESULTADOS)
    a = p.parse_args(argv)

    elegidos = [e.strip().upper() for e in a.experimentos.split(",") if e.strip()]
    if desconocidos := [e for e in elegidos if e not in EXPERIMENTOS]:
        p.error(f"experimentos desconocidos: {', '.join(desconocidos)} (hay {', '.join(EXPERIMENTOS)})")
    comun.guardar_entorno(a.salida)
    for nombre in elegidos:
        comun.avisar(f"--- {nombre} ---")
        EXPERIMENTOS[nombre](a.salida, a.rapido)
    comun.avisar(f"Listo: resultados en {a.salida}")


if __name__ == "__main__":
    main()
