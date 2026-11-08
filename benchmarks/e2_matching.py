"""E2: ¿escala el matching con procesos? ¿Y con hilos?  E3: ¿cómo afecta el tamaño del chunk? (T17)

Se usa la unidad de trabajo real del matching (`crear_tareas` + `vincular_lote`) sobre productos
sintéticos: cada "fila" es un producto sin EAN que se compara contra su bloque de tamaño. Los
bloques tienen 50 productos, así el costo por fila es el mismo para cualquier cantidad de filas.

- E2: 50 mil, 200 mil y 1 millón de filas; 1, 2, 4 y 8 trabajadores, con procesos y con hilos.
- E3: 200 mil filas con 8 procesos y chunks de 100, 1.000 y 10.000 filas por tarea.

Se mide desde que las tareas están armadas hasta tener todos los vínculos (incluye arrancar el
pool). Cada variante tiene que encontrar exactamente los mismos vínculos que la secuencial.
"""
import hashlib
import itertools
import multiprocessing
import random
import time
from collections import defaultdict
from concurrent.futures import Executor, ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from benchmarks import comun
from canasta.config import N_PROCESOS, TAM_CHUNK_MATCHING, UMBRAL_SIMILITUD
from canasta.models import ProductoMatching, Vinculo
from canasta.pipeline.matching import crear_tareas, preparar, vincular_lote

FILAS = (50_000, 200_000, 1_000_000)
TRABAJADORES = (1, 2, 4, 8)
FILAS_E3 = 200_000
CHUNKS_E3 = (100, 1_000, 10_000)
BLOQUE = 50              # productos por bloque de tamaño
SEMILLA = 42

_TIPOS = ("queso salame jamon leche yerba arroz fideos galletitas aceite cafe dulce mermelada salchicha "
          "bondiola lomo asado vacio pollo manzana tomate papa cebolla lechuga zapallo banana naranja pan "
          "harina azucar sal").split()
_VARIANTES = ("cremoso azul cocido entera suave largo integral clasico light picado fino grueso natural "
              "rallado tostado molido rojo verde blanco negro especial premium casero artesanal fresco "
              "congelado ahumado criollo dulce").split()
_MARCAS = [f"marca{i}" for i in range(40)] + [""] * 10      # una de cada 5, sin marca
_EMPRESAS = [frozenset({e}) for e in ("9", "10", "11", "12", "13", "15", "21", "36")]


def productos_sinteticos(n: int, bloque: int = BLOQUE, semilla: int = SEMILLA) -> list[ProductoMatching]:
    """`n` productos ya preparados para el matching, en bloques de `bloque` del mismo tamaño.
    El 80 % no tiene EAN (son las filas que se comparan). Misma semilla, mismos productos."""
    rnd = random.Random(semilla)
    productos = []
    for i in range(n):
        b = i // bloque
        descripcion = f"{rnd.choice(_TIPOS)} {rnd.choice(_VARIANTES)} {rnd.choice(_VARIANTES)}"
        ean = None if rnd.random() < 0.8 else f"779{i:010d}"
        productos.append(preparar(ProductoMatching(
            f"{i:08d}", ean, descripcion, rnd.choice(_MARCAS), round(0.1 + b * 0.001, 3),
            ("kg", "l", "un")[b % 3], rnd.choice(_EMPRESAS))))
    return productos


def vincular_secuencial(tareas: list, umbral: float = UMBRAL_SIMILITUD) -> list[Vinculo]:
    """Línea base: las mismas tareas, una detrás de otra en este proceso."""
    return [v for lote, candidatos in tareas for v in vincular_lote(lote, candidatos, umbral)]


def vincular_con(ejecutor: Executor, tareas: list, umbral: float = UMBRAL_SIMILITUD) -> list[Vinculo]:
    """Reparte las tareas en un pool (de procesos o de hilos) y junta los vínculos en orden."""
    lotes, candidatos = zip(*tareas) if tareas else ((), ())
    return [v for vinculos in ejecutor.map(vincular_lote, lotes, candidatos, itertools.repeat(umbral))
            for v in vinculos]


def _ejecutor(modo: str, trabajadores: int) -> Executor:
    if modo == "procesos":
        return ProcessPoolExecutor(max_workers=trabajadores, mp_context=multiprocessing.get_context("spawn"))
    return ThreadPoolExecutor(max_workers=trabajadores)


def _huella(vinculos: list[Vinculo]) -> str:
    return hashlib.sha256(repr(sorted(vinculos, key=lambda v: (v.codigo, v.otro))).encode()).hexdigest()[:16]


def _medir(modo: str, trabajadores: int, tareas: list) -> tuple[float, list[Vinculo], comun.Consumo]:
    with comun.medir_consumo(incluir_hijos=True) as consumo:
        t0 = time.perf_counter()
        if modo == "secuencial":
            vinculos = vincular_secuencial(tareas)
        else:
            with _ejecutor(modo, trabajadores) as ejecutor:
                vinculos = vincular_con(ejecutor, tareas)
        segundos = time.perf_counter() - t0
    return segundos, vinculos, consumo


def _correr(variantes: list[tuple[str, int, int]], filas_por_variante: int, calentamiento: int,
            repeticiones: int, etiqueta: str) -> list[dict]:
    """Mide cada (modo, trabajadores, tam_chunk) con la misma lista de productos."""
    productos = productos_sinteticos(filas_por_variante)
    tareas_por_chunk: dict[int, list] = {}
    filas = []
    for modo, trabajadores, tam_chunk in variantes:
        tareas = tareas_por_chunk.setdefault(tam_chunk, crear_tareas(productos, tam_chunk))
        for rep in range(-calentamiento, repeticiones):
            segundos, vinculos, consumo = _medir(modo, trabajadores, tareas)
            if rep < 0:
                continue
            filas.append({
                "modo": modo, "filas": filas_por_variante, "trabajadores": trabajadores, "tam_chunk": tam_chunk,
                "repeticion": rep + 1, "segundos": round(segundos, 4),
                "cpu_pct": consumo.cpu_pct, "cpu_maquina_pct": consumo.cpu_maquina_pct,
                "mem_pico_mb": consumo.mem_pico_mb, "vinculos": len(vinculos), "huella": _huella(vinculos),
            })
        comun.avisar(f"{etiqueta}  n={filas_por_variante:<8} {modo:<10} t={trabajadores:<2} "
                     f"chunk={tam_chunk:<6} {filas[-1]['segundos']:.2f} s")
    return filas


def correr_e2(
    salida: Path = comun.RESULTADOS,
    filas: tuple[int, ...] = FILAS,
    trabajadores: tuple[int, ...] = TRABAJADORES,
    calentamiento: int = comun.CALENTAMIENTO,
    repeticiones: int = comun.REPETICIONES,
) -> list[dict]:
    """E2 completo: escribe `e2_matching.csv`, `e2_resumen.csv` y `e2_speedup.png`."""
    mediciones = []
    for n in filas:
        variantes = [("secuencial", 1, TAM_CHUNK_MATCHING)] + [
            (modo, t, TAM_CHUNK_MATCHING) for modo in ("procesos", "hilos") for t in trabajadores]
        mediciones += _correr(variantes, n, calentamiento, repeticiones, "E2")
    resumen = resumir(mediciones)
    comun.escribir_csv(salida / "e2_matching.csv", mediciones)
    comun.escribir_csv(salida / "e2_resumen.csv", resumen)
    graficar_e2(resumen, salida)
    return resumen


def correr_e3(
    salida: Path = comun.RESULTADOS,
    filas: int = FILAS_E3,
    chunks: tuple[int, ...] = CHUNKS_E3,
    procesos: int = N_PROCESOS,
    calentamiento: int = comun.CALENTAMIENTO,
    repeticiones: int = comun.REPETICIONES,
) -> list[dict]:
    """E3 completo: escribe `e3_chunk.csv`, `e3_resumen.csv` y `e3_chunk.png`."""
    variantes = [("secuencial", 1, chunks[0])] + [("procesos", procesos, c) for c in chunks]
    mediciones = _correr(variantes, filas, calentamiento, repeticiones, "E3")
    resumen = resumir(mediciones)
    comun.escribir_csv(salida / "e3_chunk.csv", mediciones)
    comun.escribir_csv(salida / "e3_resumen.csv", resumen)
    graficar_e3(resumen, salida)
    return resumen


def resumir(mediciones: list[dict]) -> list[dict]:
    """Mediana y desvío por variante; speedup y eficiencia contra la secuencial con las mismas
    filas; y si todas las repeticiones dieron los mismos vínculos que la secuencial."""
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for m in mediciones:
        grupos[(m["filas"], m["modo"], m["trabajadores"], m["tam_chunk"])].append(m)
    base = {}
    for (n, modo, _, _), g in grupos.items():
        if modo == "secuencial":
            base[n] = (comun.mediana_y_desvio([m["segundos"] for m in g])[0], g[0]["huella"])
    resumen = []
    for (n, modo, trabajadores, tam_chunk), g in grupos.items():
        mediana, desvio = comun.mediana_y_desvio([m["segundos"] for m in g])
        speedup, eficiencia = comun.speedup_y_eficiencia(base[n][0], mediana, trabajadores)
        resumen.append({
            "modo": modo, "filas": n, "trabajadores": trabajadores, "tam_chunk": tam_chunk,
            "repeticiones": len(g), "mediana_s": round(mediana, 4), "desvio_s": round(desvio, 4),
            "throughput": round(n / mediana, 1), "speedup": speedup, "eficiencia": eficiencia,
            "cpu_maquina_pct": comun.mediana_y_desvio([m["cpu_maquina_pct"] for m in g])[0],
            "mem_pico_mb": max(m["mem_pico_mb"] for m in g),
            "mismo_resultado": all(m["huella"] == base[n][1] for m in g),
        })
    return resumen


def graficar_e2(resumen: list[dict], salida: Path) -> None:
    """Speedup contra cantidad de trabajadores, un panel por cantidad de filas, con la línea ideal."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    filas = sorted({r["filas"] for r in resumen})
    fig, ejes = plt.subplots(1, len(filas), figsize=(5 * len(filas), 4), squeeze=False)
    for eje, n in zip(ejes[0], filas):
        maximo = 1
        for modo, color in (("procesos", "tab:blue"), ("hilos", "tab:orange")):
            puntos = sorted((r for r in resumen if r["filas"] == n and r["modo"] == modo),
                            key=lambda r: r["trabajadores"])
            x = [r["trabajadores"] for r in puntos]
            eje.plot(x, [r["speedup"] for r in puntos], marker="o", label=modo, color=color)
            maximo = max([maximo, *x])
        eje.plot([1, maximo], [1, maximo], linestyle="--", color="gray", label="ideal")
        eje.set_title(f"{n:,} filas".replace(",", "."))
        eje.set_xlabel("Trabajadores")
        eje.set_ylabel("Speedup vs secuencial")
        eje.grid(True, alpha=0.3)
        eje.legend()
    fig.suptitle("E2: matching con procesos y con hilos\n(mediana de las repeticiones)")
    fig.tight_layout()
    fig.savefig(salida / "e2_speedup.png", dpi=120)
    plt.close(fig)


def graficar_e3(resumen: list[dict], salida: Path) -> None:
    """Tiempo según el tamaño del chunk, con la secuencial como referencia."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    puntos = sorted((r for r in resumen if r["modo"] == "procesos"), key=lambda r: r["tam_chunk"])
    secuencial = next(r for r in resumen if r["modo"] == "secuencial")
    fig, eje = plt.subplots(figsize=(6, 4))
    eje.errorbar([r["tam_chunk"] for r in puntos], [r["mediana_s"] for r in puntos],
                 yerr=[r["desvio_s"] for r in puntos], marker="o", capsize=3, color="tab:blue",
                 label=f"{puntos[0]['trabajadores']} procesos")
    eje.axhline(secuencial["mediana_s"], linestyle="--", color="gray", label="secuencial")
    eje.set_xscale("log")
    eje.set_xlabel("Filas por tarea (chunk)")
    eje.set_ylabel("Tiempo total (s)")
    eje.set_ylim(bottom=0)
    eje.grid(True, which="both", alpha=0.3)
    eje.legend()
    eje.set_title(f"E3: tamaño del chunk ({secuencial['filas']:,} filas)".replace(",", "."))
    fig.tight_layout()
    fig.savefig(salida / "e3_chunk.png", dpi=120)
    plt.close(fig)
