"""Regenera los experimentos: CSV y gráficos en benchmarks/resultados/ (RF-11.1, RNF-6.2).

    python benchmarks/run_all.py            # todo, con 1 calentamiento y 5 repeticiones
    python benchmarks/run_all.py --rapido   # versión corta para probar que funciona

Por ahora incluye E1 (T11); E2-E4 llegan en T17 y E5-E7 en T20.
La versión completa de E1 tarda alrededor de 3 horas: casi todo es el secuencial esperando la red.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # para importar `benchmarks` y `canasta`

from benchmarks import comun, e1_descargas  # noqa: E402


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="run_all")
    p.add_argument("--rapido", action="store_true",
                   help="50 endpoints, pocas concurrencias y 2 repeticiones (alrededor de 1 minuto)")
    p.add_argument("--salida", type=Path, default=comun.RESULTADOS)
    a = p.parse_args(argv)

    comun.guardar_entorno(a.salida)
    if a.rapido:
        e1_descargas.correr(a.salida, endpoints=(50,), concurrencias=(4, 16, 64), repeticiones=2)
    else:
        e1_descargas.correr(a.salida)
    comun.avisar(f"Listo: resultados en {a.salida}")


if __name__ == "__main__":
    main()
