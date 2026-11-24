"""Punto de entrada por línea de comandos."""
import argparse
import logging
from pathlib import Path

from canasta.config import (
    ATRIBUCION, AVISO_PRECIOS, BASE_INICIAL, CENTRO, COSTO_FIJO, DATA_DIR, DB_PATH, DISTANCIA_MAXIMA_KM, K_COMERCIOS, K_MAXIMO,
    M_CANDIDATAS, MOCK_URL, N_PROCESOS, NIVEL_LOG, RADIO_KM, UMBRAL_SIMILITUD, ConfigDescargas,
)
from canasta.formato import direccion, kilometros, nombre_cadena, nombre_sucursal, pesos
from canasta.models import Cercania, Fuente, SinSucursalesCerca
from canasta.zona import Zona


def _zip_mas_reciente() -> Path | None:
    zips = sorted((DATA_DIR / "raw").glob("sepa_*.zip"), key=lambda p: p.stat().st_mtime)
    return zips[-1] if zips else None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="canasta")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--log", default=NIVEL_LOG, type=str.upper, choices=["DEBUG", "INFO", "WARNING", "ERROR"],
                        help="nivel de detalle del registro (INFO: inicio, fin y contadores de cada etapa)")
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("initdb", help="crear el esquema SQLite (una base vacía, si todavía no hay ninguna)")

    p_emp = sub.add_parser("empaquetar", help="guardar la base en el ZIP que trae el repositorio")
    p_emp.add_argument("--destino", type=Path, default=BASE_INICIAL, help="ZIP a generar")

    d = ConfigDescargas()
    p_ing = sub.add_parser("ingesta", help="leer o descargar, normalizar y guardar precios")
    p_ing.add_argument("--fuente", choices=["archivo", "mock"], default="archivo",
                       help="archivo: ZIP diario de SEPA en disco; mock: servidor de prueba")
    p_ing.add_argument("--archivo", type=Path, help="ZIP diario de SEPA (por defecto, el más reciente de data/raw)")
    p_ing.add_argument("--url", default=MOCK_URL, help="URL base del servidor mock")
    p_ing.add_argument("--centro", default=f"{CENTRO[0]},{CENTRO[1]}", help="lat,lon del centro de la zona")
    p_ing.add_argument("--radio-km", type=float, default=RADIO_KM, help="radio de la zona; 0 = todo el país")
    p_ing.add_argument("--secuencial", action="store_true", help="línea base sin concurrencia")
    p_ing.add_argument("--procesos", type=int, default=N_PROCESOS, help="procesos para parsear y normalizar")
    p_ing.add_argument("--concurrencia", type=int, default=d.concurrencia, help="descargas simultáneas")
    p_ing.add_argument("--max-por-dominio", type=int, default=d.max_por_dominio, help="tope de pedidos simultáneos por dominio")
    p_ing.add_argument("--reintentos", type=int, default=d.reintentos)
    p_ing.add_argument("--timeout", type=float, default=d.timeout, help="segundos por pedido")
    p_ing.add_argument("--limite", type=int, help="cortar tras N filas en zona (solo con --secuencial)")
    p_ing.add_argument("--umbral", type=float, default=UMBRAL_SIMILITUD,
                       help="similitud mínima (0 a 100) para vincular productos sin EAN entre cadenas")

    sub.add_parser("resumen", help="qué hay cargado en la base")

    p_bus = sub.add_parser("buscar", help="buscar un producto y comparar precios entre cadenas")
    p_bus.add_argument("texto", nargs="+", help='palabras a buscar, ej.: leche entera serenisima')
    p_bus.add_argument("--limite", type=int, default=10)
    p_bus.add_argument("--cadena", help="solo productos que vende esta cadena (texto parcial)")
    p_bus.add_argument("--detalle", action="store_true", help="mostrar el precio en cada cadena")

    p_opt = sub.add_parser("optimizar", help="dónde conviene comprar una lista y cuánto se ahorra")
    p_opt.add_argument("lista", type=Path, help='archivo de texto, un producto por renglón: "2 x leche entera 1 l"')
    p_opt.add_argument("--k", type=int, default=K_COMERCIOS, help=f"máximo de sucursales a combinar (1 a {K_MAXIMO})")
    p_opt.add_argument("--m", type=int, default=M_CANDIDATAS,
                       help="sucursales candidatas: las más baratas comprando todo en una sola")
    p_opt.add_argument("--costo-fijo", type=float, default=COSTO_FIJO, help="$ por cada sucursal adicional (traslado)")
    p_opt.add_argument("--penalizacion", type=float,
                       help="$ por unidad faltante (por defecto, el precio más caro de ese producto en la zona)")
    p_opt.add_argument("--procesos", type=int, default=N_PROCESOS,
                       help="procesos para evaluar las combinaciones (solo si son muchas)")
    p_opt.add_argument("--cerca", nargs=2, type=float, metavar=("LAT", "LON"),
                       help="tu ubicación, ej.: --cerca -38.0016 -57.5502")
    p_opt.add_argument("--cercanas", type=int,
                       help=f"comparar solo en las N sucursales más cercanas a --cerca (hasta {DISTANCIA_MAXIMA_KM:g} km)")

    args = parser.parse_args(argv)
    logging.basicConfig(level=args.log, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    if args.comando not in ("initdb", "empaquetar"):
        from canasta.db.inicial import restaurar_base
        if restaurar_base(args.db):
            print("Base de datos inicial lista.")
            print()
    if args.comando == "initdb":
        from canasta.db.conexion import init_db
        init_db(args.db)
        print("Base creada.")
    elif args.comando == "empaquetar":
        from canasta.db.inicial import empaquetar_base
        bytes_zip = empaquetar_base(args.db, args.destino)
        print(f"Base guardada en {args.destino} ({round(bytes_zip / 1_000_000)} MB).")
    elif args.comando == "ingesta":
        _ingesta(args)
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
        _optimizar(args)


def _ingesta(args) -> None:
    from canasta.pipeline import coordinador, secuencial
    from canasta.pipeline.trabajo import verificar_conteo

    if args.limite is not None and not args.secuencial:
        raise SystemExit("--limite solo funciona con --secuencial: en el modo concurrente las empresas "
                         "se procesan a la vez y el corte no sería reproducible.")
    if not 0 <= args.umbral <= 100:
        raise SystemExit("--umbral va de 0 a 100 (por defecto, %g)." % UMBRAL_SIMILITUD)
    if args.fuente == "archivo":
        archivo = args.archivo or _zip_mas_reciente()
        if archivo is None:
            raise SystemExit("No hay ZIP de SEPA en data/raw; pasá --archivo o usá --fuente mock.")
        fuente = Fuente.archivo(archivo)
    else:
        fuente = Fuente.mock(args.url)
    zona = None
    if args.radio_km > 0:
        lat, lon = (float(x) for x in args.centro.split(","))
        zona = Zona(centro=(lat, lon), radio_km=args.radio_km)
    cfg = ConfigDescargas(concurrencia=args.concurrencia, max_por_dominio=args.max_por_dominio,
                          reintentos=args.reintentos, timeout=args.timeout)
    try:
        if args.secuencial:
            reporte = secuencial.ejecutar(fuente, args.db, zona, args.limite, descargas=cfg, umbral=args.umbral)
        else:
            reporte = coordinador.ejecutar(fuente, args.db, zona, procesos=args.procesos, descargas=cfg,
                                           umbral=args.umbral)
    except RuntimeError as e:
        raise SystemExit(str(e)) from None
    modo = "secuencial" if args.secuencial else f"concurrente, {args.procesos} procesos"
    print(f"Ingesta {modo} desde {fuente.tipo}: {fuente.ubicacion}\n")
    _imprimir_reporte(reporte)
    if reporte.fallidos:
        print(f"\n{len(reporte.fallidos)} descargas fallidas:")
        for f in reporte.fallidos[:5]:
            print(f"    {f.url}  ({f.motivo}, {f.intentos} intentos)")
        if len(reporte.fallidos) > 5:
            print(f"    ... y {len(reporte.fallidos) - 5} más")
    if reporte.interrumpido:
        print("\nIngesta interrumpida: se guardó completo todo lo que estaba en curso.")
    print("conteo OK" if verificar_conteo(reporte) else "¡ERROR: se perdieron filas!")


def _optimizar(args) -> None:
    from canasta.db.conexion import conectar
    from canasta.optimizador.servicio import optimizar_lista

    if not 1 <= args.k <= K_MAXIMO:
        raise SystemExit(f"--k va de 1 a {K_MAXIMO}: es la cantidad máxima de sucursales en las que comprar.")
    if args.m < 1:
        raise SystemExit("--m tiene que ser al menos 1.")
    cercania = _leer_cerca(args.cerca, args.cercanas)
    if not args.lista.exists():
        raise SystemExit(f"No existe la lista {args.lista}: escribí un archivo de texto con un producto por renglón.")
    if not args.db.exists():
        raise SystemExit(f"No existe {args.db}; corré primero: python -m canasta ingesta")
    con = conectar(args.db)
    try:
        resultado = optimizar_lista(con, args.lista.read_text(encoding="utf-8"), k=args.k, m=args.m,
                                    costo_fijo=args.costo_fijo, penalizacion=args.penalizacion,
                                    procesos=args.procesos, cercania=cercania)
    except SinSucursalesCerca as e:
        raise SystemExit(f"{e} Revisá la ubicación que pasaste con --cerca LAT LON.") from None
    except ValueError as e:
        raise SystemExit(str(e)) from None
    finally:
        con.close()
    _imprimir_optimizacion(resultado)


def _leer_cerca(cerca: list[float] | None, cercanas: int | None) -> Cercania | None:
    """La ubicación y la cantidad de sucursales cercanas de --cerca y --cercanas: las dos o ninguna."""
    if cerca is None and cercanas is None:
        return None
    if cerca is None or cercanas is None:
        raise SystemExit("--cerca y --cercanas van juntas: pasá tu ubicación (--cerca LAT LON) y cuántas "
                         "sucursales cercanas usar (--cercanas N).")
    lat, lon = cerca
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise SystemExit("--cerca va como LAT LON (latitud entre -90 y 90, longitud entre -180 y 180), "
                         "ej.: --cerca -38.0016 -57.5502")
    if cercanas < 1:
        raise SystemExit("--cercanas tiene que ser al menos 1.")
    return Cercania(lat, lon, cercanas)


def _imprimir_optimizacion(r) -> None:
    sucursales = {s.id: s for s in r.sucursales}
    mejor = r.mejor
    n = len(mejor.sucursales)
    if r.cercanas:
        c, lejos = len(r.cercanas), kilometros(r.cercanas[-1].distancia_km)
        print(f"Comparando en tu sucursal más cercana (a {lejos}).\n" if c == 1 else
              f"Comparando en tus {c} sucursales más cercanas (la más lejana, a {lejos}).\n")
    print(f"Mejor opción: {pesos(mejor.total)} en {n} sucursal{'es' if n > 1 else ''}")
    for i, s in enumerate(mejor.sucursales, 1):
        c = sucursales[s]
        print(f"  [{i}] {nombre_sucursal(c)}" + (f" ({direccion(c)})" if direccion(c) else ""))
    marca = {s: str(i) for i, s in enumerate(mejor.sucursales, 1)}
    print(f"\n{'Ítem':<26} {'Producto elegido':<44} {'Suc.':>4} {'Precio':>12} {'$/kg·l·un':>12} {'Subtotal':>12}")
    for c in mejor.detalle:
        item = f"{c.item.item.cantidad} x {c.item.item.texto}"
        if c.sucursal is None:
            print(f"{item[:26]:<26} {c.item.descripcion[:44]:<44} {'-':>4} {'no se consigue':>12} {'':>12} "
                  f"{pesos(c.subtotal):>12}")
            continue
        por_unidad = pesos(c.precio_por_unidad) if c.precio_por_unidad else "-"
        print(f"{item[:26]:<26} {c.item.descripcion[:44]:<44} {marca[c.sucursal]:>4} {pesos(c.precio):>12} "
              f"{por_unidad:>12} {pesos(c.subtotal):>12}")
    if mejor.faltantes:
        print(f"({mejor.faltantes} ítem(s) no se consiguen: se suma una penalización por cada uno)")
    if r.no_encontrados:
        print(f"\nNo encontrados: {', '.join(i.texto for i in r.no_encontrados)}"
              "  (probá con otras palabras: python -m canasta buscar ...)")
    unica, cara = r.mejor_unica, r.ranking[-1]
    print("\nAhorro:")
    print(f"  frente a la mejor sucursal única ({nombre_sucursal(sucursales[unica.sucursales[0]])}, "
          f"{pesos(unica.total)}): {pesos(r.ahorro_vs_unica)}")
    print(f"  frente al promedio de {len(r.ranking)} sucursales ({pesos(r.promedio)}): {pesos(r.ahorro_vs_promedio)}")
    print(f"  frente a la más cara ({nombre_sucursal(sucursales[cara.sucursales[0]])}, {pesos(cara.total)}): "
          f"{pesos(r.ahorro_vs_mas_cara)}")
    print(f"\n{ATRIBUCION}. {AVISO_PRECIOS}")


def _miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _imprimir_reporte(reporte) -> None:
    from canasta.pipeline.trabajo import ETAPAS

    print(f"{'Etapa':<14} {'Entradas':>12} {'Salidas':>12} {'Descartes':>12}  Detalle")
    for nombre in sorted(reporte.etapas, key=lambda e: ETAPAS.index(e) if e in ETAPAS else len(ETAPAS)):
        c = reporte.etapas[nombre]
        motivos = {k.removeprefix("descarte_"): v for k, v in c.items() if k.startswith("descarte_") and v}
        detalle = ", ".join(f"{m}: {_miles(v)}" for m, v in sorted(motivos.items()))
        if c["reintentos"]:
            detalle = f"{detalle}  (reintentos: {_miles(c['reintentos'])})".lstrip()
        print(f"{nombre:<14} {_miles(c['entradas']):>12} {_miles(c['salidas']):>12} "
              f"{_miles(sum(motivos.values())):>12}  {detalle}")
    print(f"Tiempo: {reporte.segundos:.1f} s".replace(".", ","))


def _imprimir_resumen(r: dict) -> None:
    print(f"Fechas: {', '.join(r['fechas']) or '-'}")
    print(f"Sucursales: {r['sucursales']}   Productos: {r['productos']}   Precios: {r['precios']}")
    print(f"Vinculados por similitud: {r['vinculados'][0]} productos en {r['vinculados'][1]} grupos\n")
    print(f"{'Cadena':<45} {'Sucursales':>10} {'Productos':>10} {'Precios':>10}")
    for cadena, suc, prod, prec in r["por_cadena"]:
        print(f"{nombre_cadena(cadena)[:45]:<45} {suc:>10} {prod:>10} {prec:>10}")


def _imprimir_busqueda(resultados: list, detalle: bool) -> None:
    if not resultados:
        print("Sin resultados. Probá con menos palabras o sin tildes.")
        return
    print(f"{'Producto':<46} {'Presentación':>12} {'Más barato':>12} {'Más caro':>12} {'Cadenas':>8} {'$/kg·l·un':>12}")
    for r in resultados:
        por_unidad = pesos(r.por_unidad) if r.por_unidad else "-"
        print(f"{r.descripcion[:46]:<46} {r.presentacion:>12} {pesos(r.minimo):>12} "
              f"{pesos(r.maximo):>12} {r.cadenas:>8} {por_unidad:>12}")
        if detalle:
            for d in r.detalle:
                print(f"    {nombre_cadena(d.cadena)[:30]:<30} {d.sucursal[:28]:<28} {pesos(d.precio):>12}")
            print()
