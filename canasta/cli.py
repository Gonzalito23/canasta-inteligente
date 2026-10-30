"""Punto de entrada por línea de comandos."""
import argparse
from pathlib import Path

from canasta.config import CENTRO, DATA_DIR, DB_PATH, RADIO_KM
from canasta.zona import Zona


def _zip_mas_reciente() -> Path | None:
    zips = sorted((DATA_DIR / "raw").glob("sepa_*.zip"), key=lambda p: p.stat().st_mtime)
    return zips[-1] if zips else None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="canasta")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("initdb", help="crear el esquema SQLite")

    p_ing = sub.add_parser("ingesta", help="leer, normalizar y guardar precios")
    p_ing.add_argument("--archivo", type=Path, help="ZIP diario de SEPA (por defecto, el más reciente de data/raw)")
    p_ing.add_argument("--centro", default=f"{CENTRO[0]},{CENTRO[1]}", help="lat,lon del centro de la zona")
    p_ing.add_argument("--radio-km", type=float, default=RADIO_KM, help="radio de la zona; 0 = todo el país")
    p_ing.add_argument("--limite", type=int, help="cortar tras N filas en zona")
    p_ing.add_argument("--secuencial", action="store_true", help="línea base sin concurrencia")

    p_opt = sub.add_parser("optimizar", help="canasta óptima para una lista")
    p_opt.add_argument("lista", help="archivo de texto, un producto por línea")
    p_opt.add_argument("--k", type=int, default=1, help="máximo de comercios a combinar")

    args = parser.parse_args(argv)
    if args.comando == "initdb":
        from canasta.db.conexion import init_db
        init_db(args.db)
        print("Base creada.")
    elif args.comando == "ingesta":
        if not args.secuencial:
            raise SystemExit("El modo concurrente todavía no está implementado (T8); usá --secuencial.")
        from canasta.pipeline import secuencial
        archivo = args.archivo or _zip_mas_reciente()
        if archivo is None:
            raise SystemExit("No hay ZIP de SEPA en data/raw; pasá --archivo.")
        zona = None
        if args.radio_km > 0:
            lat, lon = (float(x) for x in args.centro.split(","))
            zona = Zona(centro=(lat, lon), radio_km=args.radio_km)
        c = secuencial.ejecutar(archivo, args.db, zona, args.limite)
        for k in sorted(c):
            print(f"{k:>28}: {c[k]}")
        print("conteo OK" if secuencial.verificar_conteo(c) else "¡ERROR: se perdieron filas!")
    else:
        raise SystemExit(f"'{args.comando}' todavía no está implementado")
