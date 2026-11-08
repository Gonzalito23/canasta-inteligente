"""E5: ¿y el pipeline completo?  E6: ¿qué hace la contrapresión?  E7: ¿es correcto? (T20)

Los tres corren la ingesta real (`secuencial.ejecutar` y `coordinador.ejecutar`), extremo a
extremo: descarga o lectura, parseo, normalización, escritura en SQLite y matching.

- E5: secuencial contra concurrente, con el mock (50 y 200 sucursales, 100 ms de latencia) y, si se
  le pasa, con el ZIP real de SEPA. Tiempo total y tiempo hasta el primer resultado (la primera
  empresa guardada en la base).
- E6: la ingesta concurrente con colas de 1, 10, 100 y 1.000 lugares. El mock responde enseguida y
  el escritor es la etapa lenta: sin contrapresión, todo lo descargado se acumula en memoria.
  Memoria pico del proceso principal (donde viven las colas) y tiempo.
- E7: la misma entrada con el modo secuencial y con 1, 2, 4 y 8 procesos (el mock falla en algunos
  pedidos, siempre en los mismos). Hash de la base (`consultas.huella`) y verificación del conteo.

Cada corrida usa una base nueva en una carpeta temporal.
"""
import tempfile
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from benchmarks import comun
from canasta.config import N_PROCESOS, ConfigDescargas
from canasta.consultas import huella
from canasta.db.conexion import conectar
from canasta.models import Fuente
from canasta.pipeline import coordinador, secuencial
from canasta.pipeline.trabajo import verificar_conteo
from canasta.zona import Zona
from mock_server.app import ConfigMock

ENDPOINTS_E5 = (50, 200)
LATENCIA_MS = 100
PRODUCTOS = 1_000
COLAS_E6 = (1, 10, 100, 1_000)
ENDPOINTS_E6 = 300
PRODUCTOS_E6 = 3_000
PROCESOS_E7 = (1, 2, 4, 8)
ENDPOINTS_E7 = 100
DESCARGAS = ConfigDescargas(concurrencia=32, max_por_dominio=32, reintentos=3, backoff_base=0.01, timeout=30)


@contextmanager
def _primer_resultado():
    """Anota cuándo termina de guardarse la primera empresa, en los dos modos. Envuelve la misma
    función que usan (`escribir_resultado`) y la deja como estaba al salir."""
    marca = {"t": None}
    originales = {m: m.escribir_resultado for m in (secuencial, coordinador)}

    def envuelta(escritor, resultado, _real=originales[secuencial]):
        contador = _real(escritor, resultado)
        if marca["t"] is None:
            marca["t"] = time.perf_counter()
        return contador

    for m in originales:
        m.escribir_resultado = envuelta
    try:
        yield marca
    finally:
        for m, f in originales.items():
            m.escribir_resultado = f


def ingestar(modo: str, fuente: Fuente, db: Path, procesos: int = N_PROCESOS, tam_cola: int | None = None,
             descargas: ConfigDescargas = DESCARGAS):
    """Una ingesta completa con el modo pedido. Devuelve el Reporte."""
    if modo == "secuencial":
        return secuencial.ejecutar(fuente, db, zona=Zona(), descargas=descargas)
    opciones = {} if tam_cola is None else {"tam_cola": tam_cola}
    return coordinador.ejecutar(fuente, db, zona=Zona(), procesos=procesos, descargas=descargas, **opciones)


def _huella_y_precios(db: Path) -> tuple[str, int]:
    con = conectar(db)
    try:
        return huella(con), con.execute("SELECT COUNT(*) FROM precio").fetchone()[0]
    finally:
        con.close()


# ------------------------------------------------------------------------------------------- E5
def correr_e5(
    salida: Path = comun.RESULTADOS,
    endpoints: tuple[int, ...] = ENDPOINTS_E5,
    latencia_ms: float = LATENCIA_MS,
    productos: int = PRODUCTOS,
    archivo: Path | None = None,
    procesos: int = N_PROCESOS,
    calentamiento: int = comun.CALENTAMIENTO,
    repeticiones: int = comun.REPETICIONES,
) -> list[dict]:
    """E5 completo: escribe `e5_pipeline.csv`, `e5_resumen.csv` y `e5_pipeline.png`."""
    fuentes = []
    for n in endpoints:
        fuentes.append((f"mock {n} sucursales", ConfigMock(n=n, latencia_ms=latencia_ms, productos=productos,
                                                            precalentar=True)))
    if archivo is not None:
        fuentes.append((f"SEPA {Path(archivo).name}", Path(archivo)))
    mediciones = []
    for nombre, origen in fuentes:
        with _fuente(origen) as fuente:
            for modo in ("secuencial", "concurrente"):
                for rep in range(-calentamiento, repeticiones):
                    with tempfile.TemporaryDirectory() as tmp, _primer_resultado() as primero:
                        t0 = time.perf_counter()
                        r = ingestar(modo, fuente, Path(tmp) / "e5.db", procesos)
                        segundos = time.perf_counter() - t0
                        hasta_primero = (primero["t"] or time.perf_counter()) - t0
                    if rep < 0:
                        continue
                    mediciones.append({
                        "fuente": nombre, "modo": modo, "procesos": 1 if modo == "secuencial" else procesos,
                        "repeticion": rep + 1, "segundos": round(segundos, 3),
                        "primer_resultado_s": round(hasta_primero, 3),
                        "precios": r.etapa("escritura")["salidas"], "conteo_ok": verificar_conteo(r),
                    })
                comun.avisar(f"E5  {nombre:<28} {modo:<11} {mediciones[-1]['segundos']:.2f} s "
                             f"(primer resultado {mediciones[-1]['primer_resultado_s']:.2f} s)")
    resumen = resumir_e5(mediciones)
    comun.escribir_csv(salida / "e5_pipeline.csv", mediciones)
    comun.escribir_csv(salida / "e5_resumen.csv", resumen)
    graficar_e5(resumen, salida)
    return resumen


@contextmanager
def _fuente(origen: ConfigMock | Path):
    """La fuente de una corrida de E5: el mock levantado en otro proceso o el ZIP en disco."""
    if isinstance(origen, ConfigMock):
        with comun.mock_en_proceso(origen) as url:
            yield Fuente.mock(url)
    else:
        yield Fuente.archivo(origen)


def resumir_e5(mediciones: list[dict]) -> list[dict]:
    """Mediana y desvío de cada fuente y modo; speedup del concurrente contra el secuencial."""
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for m in mediciones:
        grupos[(m["fuente"], m["modo"])].append(m)
    resumen = []
    for (fuente, modo), g in grupos.items():
        mediana, desvio = comun.mediana_y_desvio([x["segundos"] for x in g])
        primero = comun.mediana_y_desvio([x["primer_resultado_s"] for x in g])[0]
        base = comun.mediana_y_desvio([x["segundos"] for x in grupos[(fuente, "secuencial")]])[0]
        base_primero = comun.mediana_y_desvio([x["primer_resultado_s"] for x in grupos[(fuente, "secuencial")]])[0]
        speedup, eficiencia = comun.speedup_y_eficiencia(base, mediana, g[0]["procesos"])
        resumen.append({
            "fuente": fuente, "modo": modo, "procesos": g[0]["procesos"], "repeticiones": len(g),
            "mediana_s": round(mediana, 3), "desvio_s": round(desvio, 3), "primer_resultado_s": round(primero, 3),
            "speedup": speedup, "eficiencia": eficiencia,
            "speedup_primer_resultado": round(base_primero / primero, 2) if primero else 0.0,
            "precios": g[0]["precios"], "conteo_ok": all(x["conteo_ok"] for x in g),
            "mismos_precios": len({x["precios"] for x in grupos[(fuente, "secuencial")] + g}) == 1,
        })
    return resumen


def graficar_e5(resumen: list[dict], salida: Path) -> None:
    """Barras de tiempo total y de tiempo hasta el primer resultado, por fuente y modo."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fuentes = list(dict.fromkeys(r["fuente"] for r in resumen))
    fig, ejes = plt.subplots(1, 2, figsize=(11, 4))
    ancho = 0.38
    for eje, clave, titulo in ((ejes[0], "mediana_s", "Tiempo total"),
                               (ejes[1], "primer_resultado_s", "Tiempo hasta el primer resultado")):
        for j, modo in enumerate(("secuencial", "concurrente")):
            valores = [next(r[clave] for r in resumen if (r["fuente"], r["modo"]) == (f, modo)) for f in fuentes]
            barras = eje.bar([i + (j - 0.5) * ancho for i in range(len(fuentes))], valores, ancho, label=modo)
            eje.bar_label(barras, fmt="%.1f", fontsize=8)
        eje.set_xticks(range(len(fuentes)), fuentes, fontsize=8)
        eje.set_ylabel("Segundos (mediana)")
        eje.set_title(titulo)
        eje.grid(True, axis="y", alpha=0.3)
        eje.legend()
    fig.suptitle("E5: ingesta completa, secuencial vs concurrente")
    fig.tight_layout()
    fig.savefig(salida / "e5_pipeline.png", dpi=120)
    plt.close(fig)


# ------------------------------------------------------------------------------------------- E6
def correr_e6(
    salida: Path = comun.RESULTADOS,
    colas: tuple[int, ...] = COLAS_E6,
    endpoints: int = ENDPOINTS_E6,
    productos: int = PRODUCTOS_E6,
    procesos: int = N_PROCESOS,
    calentamiento: int = comun.CALENTAMIENTO,
    repeticiones: int = comun.REPETICIONES,
) -> list[dict]:
    """E6 completo: escribe `e6_contrapresion.csv`, `e6_resumen.csv` y `e6_contrapresion.png`."""
    mediciones = []
    cfg = ConfigMock(n=endpoints, latencia_ms=0, productos=productos, precalentar=True)
    descargas = replace(DESCARGAS, concurrencia=64, max_por_dominio=64)
    with comun.mock_en_proceso(cfg) as url:
        for tam_cola in colas:
            for rep in range(-calentamiento, repeticiones):
                with tempfile.TemporaryDirectory() as tmp:
                    # Solo el proceso principal: las colas viven ahí; los procesos del pool tienen
                    # siempre una empresa cada uno, sea cual sea el tamaño de la cola.
                    with comun.medir_consumo(incluir_hijos=False) as consumo:
                        t0 = time.perf_counter()
                        r = ingestar("concurrente", Fuente.mock(url), Path(tmp) / "e6.db", procesos, tam_cola,
                                     descargas)
                        segundos = time.perf_counter() - t0
                if rep < 0:
                    continue
                mediciones.append({
                    "tam_cola": tam_cola, "repeticion": rep + 1, "segundos": round(segundos, 3),
                    "mem_pico_mb": consumo.mem_pico_mb, "cpu_maquina_pct": consumo.cpu_maquina_pct,
                    "precios": r.etapa("escritura")["salidas"], "conteo_ok": verificar_conteo(r),
                })
            comun.avisar(f"E6  cola={tam_cola:<5} {mediciones[-1]['segundos']:.2f} s, "
                         f"{mediciones[-1]['mem_pico_mb']:.0f} MB")
    resumen = resumir_e6(mediciones)
    comun.escribir_csv(salida / "e6_contrapresion.csv", mediciones)
    comun.escribir_csv(salida / "e6_resumen.csv", resumen)
    graficar_e6(resumen, salida)
    return resumen


def resumir_e6(mediciones: list[dict]) -> list[dict]:
    """Mediana y desvío del tiempo y de la memoria pico por tamaño de cola."""
    grupos: dict[int, list[dict]] = defaultdict(list)
    for m in mediciones:
        grupos[m["tam_cola"]].append(m)
    resumen = []
    for tam_cola, g in sorted(grupos.items()):
        mediana, desvio = comun.mediana_y_desvio([x["segundos"] for x in g])
        memoria, desvio_mem = comun.mediana_y_desvio([x["mem_pico_mb"] for x in g])
        resumen.append({
            "tam_cola": tam_cola, "repeticiones": len(g), "mediana_s": round(mediana, 3), "desvio_s": round(desvio, 3),
            "mem_pico_mb": round(memoria, 1), "desvio_mem_mb": round(desvio_mem, 1),
            "precios": g[0]["precios"], "conteo_ok": all(x["conteo_ok"] for x in g),
        })
    return resumen


def graficar_e6(resumen: list[dict], salida: Path) -> None:
    """Memoria pico y tiempo según el tamaño de la cola (eje x logarítmico)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    x = [r["tam_cola"] for r in resumen]
    fig, (izq, der) = plt.subplots(1, 2, figsize=(10, 4))
    izq.plot(x, [r["mem_pico_mb"] for r in resumen], marker="o")
    izq.set_ylabel("Memoria pico del proceso principal (MB)")
    izq.set_title("Memoria")
    der.plot(x, [r["mediana_s"] for r in resumen], marker="o", color="tab:orange")
    der.set_ylabel("Segundos (mediana)")
    der.set_title("Tiempo total")
    for eje in (izq, der):
        eje.set_xscale("log")
        eje.set_xticks(x, [str(v) for v in x])
        eje.set_xlabel("Lugares de cada cola (maxsize)")
        eje.grid(True, alpha=0.3)
        eje.set_ylim(bottom=0)
    fig.suptitle("E6: contrapresión (mock sin latencia: el escritor es la etapa lenta)")
    fig.tight_layout()
    fig.savefig(salida / "e6_contrapresion.png", dpi=120)
    plt.close(fig)


# ------------------------------------------------------------------------------------------- E7
def correr_e7(
    salida: Path = comun.RESULTADOS,
    procesos: tuple[int, ...] = PROCESOS_E7,
    endpoints: int = ENDPOINTS_E7,
    productos: int = PRODUCTOS,
    tasa_error: float = 0.1,
    repeticiones: int = comun.REPETICIONES,
) -> list[dict]:
    """E7 completo: escribe `e7_correccion.csv`, `e7_resumen.csv` y `e7_correccion.png`."""
    mediciones = []
    cfg = ConfigMock(n=endpoints, latencia_ms=20, productos=productos, tasa_error=tasa_error, precalentar=True)
    variantes = [("secuencial", 1)] + [("concurrente", p) for p in procesos]
    for rep in range(repeticiones):
        for modo, p in variantes:
            # Un mock nuevo por corrida: los errores dependen de cuántas veces se pidió cada sucursal.
            with comun.mock_en_proceso(cfg) as url, tempfile.TemporaryDirectory() as tmp:
                db = Path(tmp) / "e7.db"
                r = ingestar(modo, Fuente.mock(url), db, p)
                hash_base, precios = _huella_y_precios(db)
            mediciones.append({
                "modo": modo, "procesos": p, "repeticion": rep + 1, "huella": hash_base[:16], "precios": precios,
                "escritura_salidas": r.etapa("escritura")["salidas"], "fallidos": len(r.fallidos),
                "conteo_ok": verificar_conteo(r), "segundos": r.segundos,
            })
            comun.avisar(f"E7  {modo:<11} procesos={p} huella {hash_base[:12]} {precios} precios")
    resumen = resumir_e7(mediciones)
    comun.escribir_csv(salida / "e7_correccion.csv", mediciones)
    comun.escribir_csv(salida / "e7_resumen.csv", resumen)
    graficar_e7(resumen, salida)
    return resumen


def resumir_e7(mediciones: list[dict]) -> list[dict]:
    """Por variante: si todas las corridas dieron el mismo hash que la secuencial y si no se perdió
    ninguna fila (lo que guardó la base es lo que contó el escritor, y el conteo cuadra)."""
    referencia = next(m["huella"] for m in mediciones if m["modo"] == "secuencial")
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for m in mediciones:
        grupos[(m["modo"], m["procesos"])].append(m)
    return [{
        "modo": modo, "procesos": p, "repeticiones": len(g),
        "huellas_distintas": len({x["huella"] for x in g}),
        "igual_a_secuencial": all(x["huella"] == referencia for x in g),
        "precios": g[0]["precios"], "fallidos": g[0]["fallidos"],
        "filas_perdidas": sum(x["escritura_salidas"] - x["precios"] for x in g),
        "conteo_ok": all(x["conteo_ok"] for x in g),
        "mediana_s": round(comun.mediana_y_desvio([x["segundos"] for x in g])[0], 3),
    } for (modo, p), g in grupos.items()]


def graficar_e7(resumen: list[dict], salida: Path) -> None:
    """Precios guardados por variante; en verde si el hash coincide con el secuencial."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    etiquetas = ["secuencial" if r["modo"] == "secuencial" else f"{r['procesos']} proc." for r in resumen]
    colores = ["tab:green" if r["igual_a_secuencial"] and r["conteo_ok"] else "tab:red" for r in resumen]
    fig, eje = plt.subplots(figsize=(7, 4))
    barras = eje.bar(etiquetas, [r["precios"] for r in resumen], color=colores)
    eje.bar_label(barras, labels=[("mismo hash" if r["igual_a_secuencial"] else "hash distinto")
                                  + f"\n{r['filas_perdidas']} perdidas" for r in resumen], fontsize=8)
    eje.set_ylabel("Precios guardados")
    eje.set_ylim(0, max(r["precios"] for r in resumen) * 1.25)
    eje.set_title("E7: misma base con 1 y con N procesos")
    eje.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(salida / "e7_correccion.png", dpi=120)
    plt.close(fig)
