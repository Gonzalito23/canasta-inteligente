"""E4: ¿cuánto acelera el optimizador paralelo? (T17)

Canastas sintéticas de 10, 20 y 40 ítems sobre M sucursales, con hasta k por combinación:
C(30,3), C(40,3) y C(50,4) (más las combinaciones de menos sucursales, que también se evalúan).
Se mide `optimizar` completo con 1 proceso (todo en el principal) y repartiendo los chunks entre
2, 4 y 8 procesos, incluido el arranque del pool. Todas las variantes tienen que elegir la misma
opción. De acá sale el umbral `MIN_TRABAJO_PARALELO` de config.py.
"""
import random
import time
from collections import defaultdict
from pathlib import Path

from benchmarks import comun
from canasta.models import Canasta, Comercio, ItemLista, ItemResuelto
from canasta.optimizador.optimizador import contar_combinaciones, optimizar

CONFIGURACIONES = ((30, 3), (40, 3), (50, 4))      # (M sucursales, k)
ITEMS = (10, 20, 40)
PROCESOS = (1, 2, 4, 8)
SEMILLA = 42


def canasta_sintetica(items: int, sucursales: int, semilla: int = SEMILLA) -> Canasta:
    """Precios al azar entre $500 y $5.000; cada sucursal no vende el 15 % de los ítems."""
    rnd = random.Random(semilla)
    resueltos = [ItemResuelto(ItemLista(f"item {i}", rnd.randint(1, 3)), f"cod{i}", f"PRODUCTO {i}", 1.0, "kg")
                 for i in range(items)]
    comercios = [Comercio(f"S{s:03d}", f"Cadena {s % 8}", f"Sucursal {s}") for s in range(sucursales)]
    precios = [[None if rnd.random() < 0.15 else round(rnd.uniform(500, 5000), 2) for _ in comercios]
               for _ in resueltos]
    for fila in precios:                      # cada ítem se vende en al menos una sucursal
        fila[0] = fila[0] or 1000.0
    return Canasta(resueltos, comercios, precios, [])


def correr(
    salida: Path = comun.RESULTADOS,
    configuraciones: tuple[tuple[int, int], ...] = CONFIGURACIONES,
    items: tuple[int, ...] = ITEMS,
    procesos: tuple[int, ...] = PROCESOS,
    calentamiento: int = comun.CALENTAMIENTO,
    repeticiones: int = comun.REPETICIONES,
) -> list[dict]:
    """E4 completo: escribe `e4_optimizador.csv`, `e4_resumen.csv` y `e4_speedup.png`."""
    mediciones = []
    for m, k in configuraciones:
        for n in items:
            canasta = canasta_sintetica(n, m)
            for p in procesos:
                for rep in range(-calentamiento, repeticiones):
                    with comun.medir_consumo(incluir_hijos=True) as consumo:
                        t0 = time.perf_counter()
                        r = optimizar(canasta, k=k, m=m, procesos=p, min_paralelo=0)
                        segundos = time.perf_counter() - t0
                    if rep < 0:
                        continue
                    mediciones.append({
                        "m": m, "k": k, "combinaciones": contar_combinaciones(m, k), "items": n, "procesos": p,
                        "repeticion": rep + 1, "segundos": round(segundos, 4),
                        "cpu_maquina_pct": consumo.cpu_maquina_pct, "mem_pico_mb": consumo.mem_pico_mb,
                        "mejor": "+".join(r.mejor.sucursales), "total": round(r.mejor.total, 2),
                    })
                comun.avisar(f"E4  M={m} k={k} items={n:<3} procesos={p:<2} {mediciones[-1]['segundos']:.2f} s")
    resumen = resumir(mediciones)
    comun.escribir_csv(salida / "e4_optimizador.csv", mediciones)
    comun.escribir_csv(salida / "e4_resumen.csv", resumen)
    graficar(resumen, salida)
    return resumen


def resumir(mediciones: list[dict]) -> list[dict]:
    """Mediana y desvío; speedup y eficiencia contra 1 proceso con la misma configuración; y si
    todas las repeticiones eligieron la misma opción que con 1 proceso."""
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for med in mediciones:
        grupos[(med["m"], med["k"], med["items"], med["procesos"])].append(med)
    base = {}
    for (m, k, n, p), g in grupos.items():
        if p == 1:
            base[m, k, n] = (comun.mediana_y_desvio([x["segundos"] for x in g])[0], (g[0]["mejor"], g[0]["total"]))
    resumen = []
    for (m, k, n, p), g in grupos.items():
        mediana, desvio = comun.mediana_y_desvio([x["segundos"] for x in g])
        speedup, eficiencia = comun.speedup_y_eficiencia(base[m, k, n][0], mediana, p)
        resumen.append({
            "m": m, "k": k, "combinaciones": g[0]["combinaciones"], "items": n, "procesos": p,
            "repeticiones": len(g), "mediana_s": round(mediana, 4), "desvio_s": round(desvio, 4),
            "speedup": speedup, "eficiencia": eficiencia,
            "cpu_maquina_pct": comun.mediana_y_desvio([x["cpu_maquina_pct"] for x in g])[0],
            "mem_pico_mb": max(x["mem_pico_mb"] for x in g),
            "mismo_resultado": all((x["mejor"], x["total"]) == base[m, k, n][1] for x in g),
        })
    return resumen


def graficar(resumen: list[dict], salida: Path) -> None:
    """Speedup contra procesos, un panel por configuración y una línea por cantidad de ítems."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    configuraciones = sorted({(r["m"], r["k"], r["combinaciones"]) for r in resumen})
    fig, ejes = plt.subplots(1, len(configuraciones), figsize=(5 * len(configuraciones), 4), squeeze=False)
    for eje, (m, k, total) in zip(ejes[0], configuraciones):
        maximo = 1
        for n in sorted({r["items"] for r in resumen}):
            puntos = sorted((r for r in resumen if (r["m"], r["k"], r["items"]) == (m, k, n)),
                            key=lambda r: r["procesos"])
            x = [r["procesos"] for r in puntos]
            eje.plot(x, [r["speedup"] for r in puntos], marker="o", label=f"{n} ítems")
            maximo = max([maximo, *x])
        eje.plot([1, maximo], [1, maximo], linestyle="--", color="gray", label="ideal")
        eje.axhline(1, color="black", linewidth=0.8)
        eje.set_title(f"M={m}, k={k}: {total:,} combinaciones".replace(",", "."))
        eje.set_xlabel("Procesos")
        eje.set_ylabel("Speedup vs 1 proceso")
        eje.grid(True, alpha=0.3)
        eje.legend()
    fig.suptitle("E4: optimizador paralelo\n(incluye arrancar el pool; mediana de las repeticiones)")
    fig.tight_layout()
    fig.savefig(salida / "e4_speedup.png", dpi=120)
    plt.close(fig)
