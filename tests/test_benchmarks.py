"""T11, T17 y T20: los benchmarks corren de punta a punta (en miniatura) y sus cálculos son correctos."""
import csv
import json

import pytest

from benchmarks import comun, e1_descargas, e2_matching, e4_optimizador, e5_pipeline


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


def _filas_csv(ruta):
    with ruta.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_medir_consumo_incluye_hijos_y_maquina():
    with comun.medir_consumo(incluir_hijos=True) as c:
        sum(i * i for i in range(200_000))
    assert c.mem_pico_mb > 0 and 0 <= c.cpu_maquina_pct <= 100


def test_productos_sinteticos_deterministas():
    a = e2_matching.productos_sinteticos(300, semilla=1)
    assert a == e2_matching.productos_sinteticos(300, semilla=1)
    assert len({(p.unidad, p.cantidad) for p in a}) == 300 // e2_matching.BLOQUE
    assert any(p.ean is None for p in a) and any(p.ean for p in a)


def test_e2_en_miniatura(tmp_path):
    """Procesos e hilos encuentran exactamente los mismos vínculos que la versión secuencial."""
    resumen = e2_matching.correr_e2(tmp_path, filas=(400,), trabajadores=(1, 2), calentamiento=0, repeticiones=1)
    assert {(r["modo"], r["trabajadores"]) for r in resumen} == {
        ("secuencial", 1), ("procesos", 1), ("procesos", 2), ("hilos", 1), ("hilos", 2)}
    assert all(r["mismo_resultado"] for r in resumen)
    assert len(_filas_csv(tmp_path / "e2_matching.csv")) == 5
    assert (tmp_path / "e2_speedup.png").stat().st_size > 0


def test_e3_en_miniatura(tmp_path):
    resumen = e2_matching.correr_e3(tmp_path, filas=400, chunks=(10, 100), procesos=2, calentamiento=0, repeticiones=1)
    assert {r["tam_chunk"] for r in resumen if r["modo"] == "procesos"} == {10, 100}
    assert all(r["mismo_resultado"] for r in resumen)
    assert (tmp_path / "e3_chunk.png").stat().st_size > 0


def test_resumir_e2_speedup_y_eficiencia():
    base = {"filas": 100, "tam_chunk": 10, "cpu_pct": 0, "cpu_maquina_pct": 0, "mem_pico_mb": 1, "huella": "x"}
    filas = [{**base, "modo": "secuencial", "trabajadores": 1, "segundos": 8.0},
             {**base, "modo": "procesos", "trabajadores": 4, "segundos": 2.5}]
    procesos = next(r for r in e2_matching.resumir(filas) if r["modo"] == "procesos")
    assert procesos["speedup"] == 3.2 and procesos["eficiencia"] == 0.8 and procesos["throughput"] == 40.0


def test_e4_en_miniatura(tmp_path):
    """El optimizador paralelo elige la misma opción que el secuencial (RF-8.5)."""
    resumen = e4_optimizador.correr(tmp_path, configuraciones=((6, 2),), items=(5,), procesos=(1, 2),
                                    calentamiento=0, repeticiones=1)
    assert {r["procesos"] for r in resumen} == {1, 2}
    assert all(r["mismo_resultado"] for r in resumen)
    assert resumen[0]["combinaciones"] == 6 + 15
    assert (tmp_path / "e4_speedup.png").stat().st_size > 0


def test_run_all_elige_experimentos(tmp_path, monkeypatch):
    from benchmarks import run_all
    llamados = []
    monkeypatch.setattr(run_all, "EXPERIMENTOS", {n: (lambda salida, rapido, n=n: llamados.append((n, rapido)))
                                                  for n in ("E1", "E2", "E3", "E4", "E5", "E6", "E7")})
    run_all.main(["--salida", str(tmp_path), "--experimentos", "e2,E4", "--rapido"])
    assert llamados == [("E2", True), ("E4", True)]
    assert (tmp_path / "entorno.json").exists()


def test_e5_en_miniatura(tmp_path):
    """Secuencial y concurrente guardan los mismos precios; se mide el primer resultado."""
    resumen = e5_pipeline.correr_e5(tmp_path, endpoints=(6,), latencia_ms=5, productos=40, procesos=2,
                                    calentamiento=0, repeticiones=1)
    assert {r["modo"] for r in resumen} == {"secuencial", "concurrente"}
    assert all(r["conteo_ok"] and r["mismos_precios"] for r in resumen)
    assert all(0 < r["primer_resultado_s"] <= r["mediana_s"] for r in resumen)
    assert (tmp_path / "e5_pipeline.png").stat().st_size > 0


def test_e5_deja_la_funcion_original():
    """El cronómetro del primer resultado envuelve escribir_resultado solo mientras mide."""
    from canasta.pipeline import coordinador, secuencial, trabajo
    with e5_pipeline._primer_resultado():
        assert secuencial.escribir_resultado is not trabajo.escribir_resultado
    assert secuencial.escribir_resultado is coordinador.escribir_resultado is trabajo.escribir_resultado


def test_e6_en_miniatura(tmp_path):
    resumen = e5_pipeline.correr_e6(tmp_path, colas=(1, 50), endpoints=10, productos=50, procesos=2,
                                    calentamiento=0, repeticiones=1)
    assert [r["tam_cola"] for r in resumen] == [1, 50]
    assert all(r["conteo_ok"] and r["mem_pico_mb"] > 0 for r in resumen)
    assert len({r["precios"] for r in resumen}) == 1
    assert (tmp_path / "e6_contrapresion.png").stat().st_size > 0


def test_e7_en_miniatura(tmp_path):
    """Mismo hash con el secuencial y con 1 y 2 procesos, aun con errores en el mock (RNF-2.5)."""
    resumen = e5_pipeline.correr_e7(tmp_path, procesos=(1, 2), endpoints=10, productos=40, tasa_error=0.3,
                                    repeticiones=1)
    assert len(resumen) == 3
    assert all(r["igual_a_secuencial"] and r["conteo_ok"] and r["filas_perdidas"] == 0 for r in resumen)
    assert (tmp_path / "e7_correccion.png").stat().st_size > 0
