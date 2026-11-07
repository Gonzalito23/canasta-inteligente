"""E1: ¿cuánto mejora la descarga con asyncio frente a secuencial y a hilos? (T11)

Contra el mock local (en otro proceso, sin errores, 200 ms de latencia) se bajan 100, 500 y
1000 sucursales de tres formas:

- secuencial: `descargar_en_serie`, la línea base de la ingesta (una descarga por vez);
- asyncio: `Colector` + `descargar_todos`, lo que usa la ingesta concurrente;
- hilos: un ThreadPoolExecutor con urllib, la alternativa clásica que se compara (RNF-2.1).

Las dos variantes concurrentes se prueban con 1 a 128 descargas simultáneas. Solo se mide la
descarga: los ZIP se descartan sin parsear.
"""
import asyncio
import json
import time
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from benchmarks import comun
from canasta.config import ConfigDescargas
from canasta.models import Descarga, Pedido, Reporte
from canasta.pipeline.colectores import Colector, crear_sesion, descargar_en_serie, descargar_todos, listar_mock
from mock_server.app import ConfigMock

ENDPOINTS = (100, 500, 1000)
CONCURRENCIAS = (1, 2, 4, 8, 16, 32, 64, 128)
LATENCIA_MS = 200
PRODUCTOS = 50          # ZIP chicos: lo que se mide es la espera de red, no el tamaño
SEMILLA = 42


@dataclass(slots=True)
class Medicion:
    """Una corrida: tiempo total, latencia de cada pedido y errores."""
    segundos: float = 0.0
    latencias: list[float] = field(default_factory=list)
    fallidos: int = 0
    reintentos: int = 0


class ColectorMedido(Colector):
    """El Colector de la ingesta, anotando cuánto tarda cada pedido (con reintentos incluidos)."""

    def __init__(self, *args, latencias: list[float], **kwargs):
        super().__init__(*args, **kwargs)
        self.latencias = latencias

    async def descargar(self, pedido: Pedido):
        t0 = time.perf_counter()
        resultado = await super().descargar(pedido)
        self.latencias.append(time.perf_counter() - t0)
        return resultado


def _config(concurrencia: int) -> ConfigDescargas:
    # El tope por dominio igual a la concurrencia: todo el mock es un solo dominio.
    return ConfigDescargas(concurrencia=concurrencia, max_por_dominio=concurrencia)


def _completar(m: Medicion, reporte: Reporte) -> Medicion:
    m.fallidos = len(reporte.fallidos)
    m.reintentos = reporte.etapa("descargas")["reintentos"]
    return m


def medir_secuencial(url: str) -> Medicion:
    """Línea base: entre una descarga y la siguiente no pasa nada más, así que el tiempo entre
    dos entregas es la latencia de cada pedido."""
    m, reporte = Medicion(), Reporte()
    t0 = anterior = time.perf_counter()
    for _ in descargar_en_serie(url, reporte, _config(1)):
        ahora = time.perf_counter()
        m.latencias.append(ahora - anterior)
        anterior = ahora
    m.segundos = time.perf_counter() - t0
    return _completar(m, reporte)


def medir_asyncio(url: str, concurrencia: int) -> Medicion:
    async def correr() -> Medicion:
        m, reporte, cfg = Medicion(), Reporte(), _config(concurrencia)
        t0 = time.perf_counter()
        async with crear_sesion(cfg) as sesion:
            pedidos = await listar_mock(sesion, url)
            colector = ColectorMedido(sesion, reporte, cfg, latencias=m.latencias)

            async def descartar(_: Descarga) -> None:
                pass

            await descargar_todos(colector, pedidos, descartar, concurrencia)
        m.segundos = time.perf_counter() - t0
        return _completar(m, reporte)

    return asyncio.run(correr())


def medir_hilos(url: str, concurrencia: int) -> Medicion:
    """Cada hilo hace pedidos bloqueantes con urllib; sin reintentos (el mock no falla en E1)."""
    m = Medicion()
    timeout = ConfigDescargas().timeout

    def bajar(ruta: str) -> bool:
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(f"{url}{ruta}", timeout=timeout) as r:
                r.read()
            ok = True
        except OSError:
            ok = False
        m.latencias.append(time.perf_counter() - t0)   # list.append es atómico con el GIL
        return ok

    t0 = time.perf_counter()
    with urllib.request.urlopen(f"{url}/indice", timeout=timeout) as r:
        rutas = json.load(r)["endpoints"]
    with ThreadPoolExecutor(max_workers=concurrencia) as pool:
        m.fallidos = sum(not ok for ok in pool.map(bajar, rutas))
    m.segundos = time.perf_counter() - t0
    return m


def _variantes(concurrencias: tuple[int, ...]) -> list[tuple[str, int]]:
    return [("secuencial", 1)] + [(modo, c) for modo in ("asyncio", "hilos") for c in concurrencias]


def _medir(modo: str, url: str, concurrencia: int) -> Medicion:
    if modo == "secuencial":
        return medir_secuencial(url)
    return (medir_asyncio if modo == "asyncio" else medir_hilos)(url, concurrencia)


def correr(
    salida: Path = comun.RESULTADOS,
    endpoints: tuple[int, ...] = ENDPOINTS,
    concurrencias: tuple[int, ...] = CONCURRENCIAS,
    latencia_ms: float = LATENCIA_MS,
    calentamiento: int = comun.CALENTAMIENTO,
    repeticiones: int = comun.REPETICIONES,
) -> list[dict]:
    """Corre todo E1 y escribe `e1_descargas.csv` (cada corrida), `e1_resumen.csv` y los gráficos."""
    filas = []
    for n in endpoints:
        cfg = ConfigMock(n=n, latencia_ms=latencia_ms, productos=PRODUCTOS, semilla=SEMILLA, precalentar=True)
        with comun.mock_en_proceso(cfg) as url:
            for modo, c in _variantes(concurrencias):
                for rep in range(-calentamiento, repeticiones):
                    with comun.medir_consumo() as consumo:
                        m = _medir(modo, url, c)
                    if rep < 0:
                        continue
                    filas.append({
                        "modo": modo, "endpoints": n, "concurrencia": c, "repeticion": rep + 1,
                        "segundos": round(m.segundos, 4), "throughput": round(n / m.segundos, 2),
                        "p50_ms": round(1000 * comun.percentil(m.latencias, 50), 1),
                        "p95_ms": round(1000 * comun.percentil(m.latencias, 95), 1),
                        "cpu_pct": consumo.cpu_pct, "mem_pico_mb": consumo.mem_pico_mb,
                        "fallidos": m.fallidos, "reintentos": m.reintentos,
                    })
                comun.avisar(f"E1  n={n:<5} {modo:<10} c={c:<4} {filas[-1]['segundos']:.2f} s")
    resumen = resumir(filas)
    comun.escribir_csv(salida / "e1_descargas.csv", filas)
    comun.escribir_csv(salida / "e1_resumen.csv", resumen)
    graficar(resumen, salida, latencia_ms)
    return resumen


def resumir(filas: list[dict]) -> list[dict]:
    """Mediana y desvío por variante, más speedup y eficiencia contra el secuencial del mismo n."""
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for f in filas:
        grupos[(f["endpoints"], f["modo"], f["concurrencia"])].append(f)
    base = {n: comun.mediana_y_desvio([f["segundos"] for f in g])[0]
            for (n, modo, _), g in grupos.items() if modo == "secuencial"}
    resumen = []
    for (n, modo, c), g in grupos.items():
        mediana, desvio = comun.mediana_y_desvio([f["segundos"] for f in g])
        speedup = base[n] / mediana
        resumen.append({
            "modo": modo, "endpoints": n, "concurrencia": c, "repeticiones": len(g),
            "mediana_s": round(mediana, 4), "desvio_s": round(desvio, 4),
            "throughput": round(n / mediana, 2), "speedup": round(speedup, 2),
            "eficiencia": round(speedup / c, 3),
            "p50_ms": round(comun.mediana_y_desvio([f["p50_ms"] for f in g])[0], 1),
            "p95_ms": round(comun.mediana_y_desvio([f["p95_ms"] for f in g])[0], 1),
            "cpu_pct": comun.mediana_y_desvio([f["cpu_pct"] for f in g])[0],
            "mem_pico_mb": max(f["mem_pico_mb"] for f in g),
            "tasa_error": round(sum(f["fallidos"] for f in g) / (n * len(g)), 4),
            "reintentos": sum(f["reintentos"] for f in g),
        })
    return resumen


def graficar(resumen: list[dict], salida: Path, latencia_ms: float = LATENCIA_MS) -> None:
    """Dos gráficos, un panel por cantidad de endpoints: tiempo y throughput vs concurrencia."""
    import matplotlib
    matplotlib.use("Agg")   # sin ventana: solo archivos
    import matplotlib.pyplot as plt

    endpoints = sorted({r["endpoints"] for r in resumen})
    for metrica, etiqueta, archivo in (("mediana_s", "Tiempo total (s)", "e1_tiempo.png"),
                                       ("throughput", "Throughput (pedidos/s)", "e1_throughput.png")):
        fig, ejes = plt.subplots(1, len(endpoints), figsize=(5 * len(endpoints), 4), squeeze=False)
        for eje, n in zip(ejes[0], endpoints):
            for modo, color in (("asyncio", "tab:blue"), ("hilos", "tab:orange")):
                puntos = sorted((r for r in resumen if r["endpoints"] == n and r["modo"] == modo),
                                key=lambda r: r["concurrencia"])
                x = [r["concurrencia"] for r in puntos]
                y = [r[metrica] for r in puntos]
                error = [r["desvio_s"] for r in puntos] if metrica == "mediana_s" else None
                eje.errorbar(x, y, yerr=error, marker="o", capsize=3, label=modo, color=color)
            sec = next(r for r in resumen if r["endpoints"] == n and r["modo"] == "secuencial")
            eje.axhline(sec[metrica], linestyle="--", color="gray", label="secuencial")
            eje.set_xscale("log", base=2)
            if metrica == "mediana_s":
                eje.set_yscale("log")
            eje.set_title(f"{n} endpoints")
            eje.set_xlabel("Descargas simultáneas")
            eje.set_ylabel(etiqueta)
            eje.grid(True, which="both", alpha=0.3)
            eje.legend()
        fig.suptitle(f"E1: descargas contra el mock\n({latencia_ms:g} ms de latencia, mediana de las repeticiones)")
        fig.tight_layout()
        fig.savefig(salida / archivo, dpi=120)
        plt.close(fig)
