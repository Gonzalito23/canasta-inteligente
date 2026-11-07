"""Piezas compartidas por todos los experimentos (RNF-6.1): entorno, mock en otro proceso,
medición de CPU y memoria, estadísticas y escritura de CSV."""
import csv
import json
import multiprocessing
import platform
import statistics
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psutil

from mock_server.app import ConfigMock, ServidorEnHilo

RAIZ = Path(__file__).resolve().parent.parent
RESULTADOS = RAIZ / "benchmarks" / "resultados"
CALENTAMIENTO = 1      # corridas que no se cuentan (cachés, conexiones, imports)
REPETICIONES = 5
_INTERVALO_MUESTREO = 0.05   # segundos entre lecturas de memoria


def entorno() -> dict:
    """Máquina en la que se corrió (RF-11.2)."""
    return {
        "cpu": platform.processor() or platform.machine(),
        "nucleos_fisicos": psutil.cpu_count(logical=False),
        "nucleos_logicos": psutil.cpu_count(logical=True),
        "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "python": platform.python_version(),
        "sistema": platform.platform(),
        "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def guardar_entorno(salida: Path) -> None:
    salida.mkdir(parents=True, exist_ok=True)
    (salida / "entorno.json").write_text(json.dumps(entorno(), indent=2, ensure_ascii=False), encoding="utf-8")


def _servir(cfg: ConfigMock, urls: multiprocessing.Queue, terminar: multiprocessing.Event) -> None:
    with ServidorEnHilo(cfg) as url:
        urls.put(url)
        terminar.wait()


@contextmanager
def mock_en_proceso(cfg: ConfigMock) -> Iterator[str]:
    """Levanta el mock en otro proceso y devuelve su URL. Así el servidor no le compite el GIL
    ni el event loop al cliente que se mide (en especial a la variante con hilos)."""
    ctx = multiprocessing.get_context("spawn")
    urls, terminar = ctx.Queue(), ctx.Event()
    proceso = ctx.Process(target=_servir, args=(cfg, urls, terminar), daemon=True)
    proceso.start()
    try:
        yield urls.get(timeout=120)
    finally:
        terminar.set()
        proceso.join(timeout=10)
        if proceso.is_alive():
            proceso.kill()


@dataclass(slots=True)
class Consumo:
    """CPU y memoria de este proceso durante un bloque medido."""
    cpu_pct: float = 0.0        # 100 = un núcleo ocupado todo el tiempo
    mem_pico_mb: float = 0.0


@contextmanager
def medir_consumo() -> Iterator[Consumo]:
    """Muestrea la memoria en un hilo aparte (se queda con el máximo) y calcula la CPU usada."""
    proceso = psutil.Process()
    consumo = Consumo(mem_pico_mb=proceso.memory_info().rss / 2**20)
    fin = threading.Event()

    def muestrear() -> None:
        while not fin.wait(_INTERVALO_MUESTREO):
            consumo.mem_pico_mb = max(consumo.mem_pico_mb, proceso.memory_info().rss / 2**20)

    hilo = threading.Thread(target=muestrear, daemon=True)
    cpu0, t0 = proceso.cpu_times(), time.perf_counter()
    hilo.start()
    try:
        yield consumo
    finally:
        fin.set()
        hilo.join()
        cpu1, segundos = proceso.cpu_times(), time.perf_counter() - t0
        usados = (cpu1.user - cpu0.user) + (cpu1.system - cpu0.system)
        consumo.cpu_pct = round(100 * usados / segundos, 1) if segundos else 0.0
        consumo.mem_pico_mb = round(max(consumo.mem_pico_mb, proceso.memory_info().rss / 2**20), 1)


def percentil(valores: list[float], p: float) -> float:
    """Percentil p (0-100) con interpolación lineal; 0 si no hay valores."""
    if not valores:
        return 0.0
    orden = sorted(valores)
    k = (len(orden) - 1) * p / 100
    i = int(k)
    return orden[i] + (orden[min(i + 1, len(orden) - 1)] - orden[i]) * (k - i)


def mediana_y_desvio(valores: list[float]) -> tuple[float, float]:
    """Mediana y desvío estándar (0 si hay una sola repetición)."""
    return statistics.median(valores), statistics.stdev(valores) if len(valores) > 1 else 0.0


def escribir_csv(ruta: Path, filas: list[dict]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)


def avisar(texto: str) -> None:
    """Progreso en pantalla: los experimentos largos tardan minutos."""
    print(texto, file=sys.stderr, flush=True)
