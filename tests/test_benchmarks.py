"""T11: el benchmark E1 corre de punta a punta (en miniatura) y sus cálculos son correctos."""
import csv
import json

import pytest

from benchmarks import comun, e1_descargas


def test_percentil_y_mediana():
    assert comun.percentil([1, 2, 3, 4, 5], 50) == 3
    assert comun.percentil([10, 20], 95) == pytest.approx(19.5)
    assert comun.percentil([], 95) == 0
    assert comun.mediana_y_desvio([2.0]) == (2.0, 0.0)


def test_resumir_calcula_speedup_y_eficiencia():
    filas = [
        {"modo": "secuencial", "endpoints": 10, "concurrencia": 1, "segundos": 2.0},
        {"modo": "asyncio", "endpoints": 10, "concurrencia": 4, "segundos": 0.5},
    ]
    for f in filas:
        f.update(p50_ms=1, p95_ms=2, cpu_pct=0, mem_pico_mb=1, fallidos=0, reintentos=0)
    asyncio_ = next(r for r in e1_descargas.resumir(filas) if r["modo"] == "asyncio")
    assert asyncio_["speedup"] == 4.0
    assert asyncio_["eficiencia"] == 1.0
    assert asyncio_["throughput"] == 20.0


def test_e1_en_miniatura(tmp_path):
    resumen = e1_descargas.correr(tmp_path, endpoints=(6,), concurrencias=(1, 3), latencia_ms=5,
                                  calentamiento=0, repeticiones=1)
    assert {(r["modo"], r["concurrencia"]) for r in resumen} == {
        ("secuencial", 1), ("asyncio", 1), ("asyncio", 3), ("hilos", 1), ("hilos", 3)}
    assert all(r["tasa_error"] == 0 for r in resumen)
    with (tmp_path / "e1_descargas.csv").open(encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 5
    assert (tmp_path / "e1_tiempo.png").stat().st_size > 0
    assert (tmp_path / "e1_throughput.png").stat().st_size > 0


def test_entorno_registrado(tmp_path):
    comun.guardar_entorno(tmp_path)
    datos = json.loads((tmp_path / "entorno.json").read_text(encoding="utf-8"))
    assert {"cpu", "nucleos_fisicos", "nucleos_logicos", "ram_gb", "python", "sistema"} <= datos.keys()
