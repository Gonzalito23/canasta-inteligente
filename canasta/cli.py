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

    sub.add_parser("resumen", help="qué hay cargado en la base")

    p_bus = sub.add_parser("buscar", help="buscar un producto y comparar precios entre cadenas")
    p_bus.add_argument("texto", nargs="+", help='palabras a buscar, ej.: leche entera serenisima')
    p_bus.add_argument("--limite", type=int, default=10)
    p_bus.add_argument("--cadena", help="solo productos que vende esta cadena (texto parcial)")
    p_bus.add_argument("--detalle", action="store_true", help="mostrar el precio en cada cadena")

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
        reporte = secuencial.ejecutar(archivo, args.db, zona, args.limite)
        _imprimir_reporte(reporte)
        print("conteo OK" if secuencial.verificar_conteo(reporte) else "¡ERROR: se perdieron filas!")
    elif args.comando in ("resumen", "buscar"):
        if not args.db.exists():
            raise SystemExit(f"No existe {args.db}; corré primero: python -m canasta ingesta --secuencial")
        from canasta import consultas
        from canasta.db.conexion import conectar
        con = conectar(args.db)
        if args.comando == "resumen":
            _imprimir_resumen(consultas.resumen(con))
        else:
            _imprimir_busqueda(consultas.buscar(con, " ".join(args.texto), args.limite, args.cadena), args.detalle)
        con.close()
    else:
        raise SystemExit(f"'{args.comando}' todavía no está implementado")


def _miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _imprimir_reporte(reporte) -> None:
    print(f"{'Etapa':<14} {'Entradas':>12} {'Salidas':>12} {'Descartes':>12}  Detalle")
    for nombre, c in reporte.etapas.items():
        motivos = {k.removeprefix("descarte_"): v for k, v in c.items() if k.startswith("descarte_") and v}
        detalle = ", ".join(f"{m}: {_miles(v)}" for m, v in sorted(motivos.items()))
        print(f"{nombre:<14} {_miles(c['entradas']):>12} {_miles(c['salidas']):>12} "
              f"{_miles(sum(motivos.values())):>12}  {detalle}")
    print(f"Tiempo: {reporte.segundos:.1f} s".replace(".", ","))


def _pesos(x: float) -> str:
    return "$" + f"{x:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _imprimir_resumen(r: dict) -> None:
    print(f"Fechas: {', '.join(r['fechas']) or '-'}")
    print(f"Sucursales: {r['sucursales']}   Productos: {r['productos']}   Precios: {r['precios']}\n")
    print(f"{'Cadena':<45} {'Sucursales':>10} {'Productos':>10} {'Precios':>10}")
    for cadena, suc, prod, prec in r["por_cadena"]:
        print(f"{cadena[:45]:<45} {suc:>10} {prod:>10} {prec:>10}")


def _imprimir_busqueda(resultados: list, detalle: bool) -> None:
    if not resultados:
        print("Sin resultados. Probá con menos palabras o sin tildes.")
        return
    print(f"{'Producto':<46} {'Presentación':>12} {'Más barato':>12} {'Más caro':>12} {'Cadenas':>8} {'$/kg·l·un':>12}")
    for r in resultados:
        por_unidad = _pesos(r.por_unidad) if r.por_unidad else "-"
        print(f"{r.descripcion[:46]:<46} {r.presentacion:>12} {_pesos(r.minimo):>12} "
              f"{_pesos(r.maximo):>12} {r.cadenas:>8} {por_unidad:>12}")
        if detalle:
            for d in r.detalle:
                print(f"    {d.cadena[:30]:<30} {d.sucursal[:28]:<28} {_pesos(d.precio):>12}")
            print()
