"""T8: pipeline concurrente. Mismo resultado que el secuencial, sin pérdidas y con apagado ordenado."""
import asyncio
import multiprocessing
import os
import signal
import subprocess
import sys
import time
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pytest

from canasta.config import ConfigDescargas
from canasta.consultas import huella
from canasta.db.conexion import conectar
from canasta.models import Fuente
from canasta.pipeline import coordinador, secuencial
from canasta.pipeline.trabajo import verificar_conteo
from canasta.zona import Zona
from mock_server.app import ConfigMock, ServidorEnHilo

RAIZ = Path(__file__).resolve().parent.parent
RAPIDO = ConfigDescargas(concurrencia=4, max_por_dominio=4, reintentos=2, backoff_base=0.01, timeout=5)


def _huella(db: Path) -> str:
    con = conectar(db)
    try:
        return huella(con)
    finally:
        con.close()


def test_resultado_determinista(sepa_zip, tmp_path):
    """Misma base con el modo secuencial, con 1 proceso y con 3 (RNF-2.5)."""
    fuente = Fuente.archivo(sepa_zip)
    secuencial.ejecutar(fuente, tmp_path / "s.db", zona=Zona())
    coordinador.ejecutar(fuente, tmp_path / "c1.db", zona=Zona(), procesos=1)
    coordinador.ejecutar(fuente, tmp_path / "c3.db", zona=Zona(), procesos=3)
    assert _huella(tmp_path / "s.db") == _huella(tmp_path / "c1.db") == _huella(tmp_path / "c3.db")


def test_no_pierde_resultados_concurrente(sepa_zip, tmp_path):
    fuente = Fuente.archivo(sepa_zip)
    s = secuencial.ejecutar(fuente, tmp_path / "s.db", zona=Zona())
    c = coordinador.ejecutar(fuente, tmp_path / "c.db", zona=Zona(), procesos=2)
    assert c.etapas == s.etapas          # las mismas cuentas, etapa por etapa
    assert verificar_conteo(c) and not c.interrumpido


def test_mock_de_punta_a_punta_con_fallas(tmp_path):
    """Algunas sucursales no se pueden bajar: la ingesta sigue, registra los fallidos y el resultado
    es el mismo en los dos modos, porque el mock falla siempre en los mismos pedidos."""
    with ServidorEnHilo(ConfigMock(n=24, latencia_ms=20, productos=40, tasa_error=0.4)) as url:
        cfg = ConfigDescargas(concurrencia=6, max_por_dominio=6, reintentos=1, backoff_base=0.01, timeout=5)
        s = secuencial.ejecutar(Fuente.mock(url), tmp_path / "s.db", zona=Zona(), descargas=cfg)
    with ServidorEnHilo(ConfigMock(n=24, latencia_ms=20, productos=40, tasa_error=0.4)) as url:
        c = coordinador.ejecutar(Fuente.mock(url), tmp_path / "c.db", zona=Zona(), procesos=2, descargas=cfg)
    for r in (s, c):
        assert verificar_conteo(r)
        assert r.etapas["descargas"]["entradas"] == 24
        assert 0 < len(r.fallidos) < 24
        assert r.etapas["descargas"]["salidas"] == r.etapas["archivos"]["entradas"]
    assert sorted(f.url.rsplit("/", 1)[1] for f in s.fallidos) == sorted(f.url.rsplit("/", 1)[1] for f in c.fallidos)
    assert _huella(tmp_path / "s.db") == _huella(tmp_path / "c.db")


async def test_apagado_ordenado(tmp_path):
    """Al activar `parar` a mitad de camino: se deja de producir, se guarda todo lo que estaba en
    curso, no quedan procesos vivos y la base queda sana (RF-7.3, RNF-3.4)."""
    db = tmp_path / "c.db"
    servidor = ServidorEnHilo(ConfigMock(n=60, latencia_ms=100, productos=30))
    with servidor as url:
        parar = asyncio.Event()

        async def interrumpir_a_mitad() -> float:
            # Se interrumpe por avance real, no por reloj: el arranque de procesos varía entre máquinas.
            while servidor.pedidos_atendidos() < 8:
                await asyncio.sleep(0.02)
            parar.set()
            return time.perf_counter()

        interrupcion = asyncio.create_task(interrumpir_a_mitad())
        r = await coordinador.ejecutar_async(Fuente.mock(url), db, zona=Zona(), procesos=2,
                                             descargas=RAPIDO, parar=parar)
        espera = time.perf_counter() - await interrupcion
    assert r.interrumpido
    assert 0 < r.etapas["descargas"]["entradas"] < 60      # se cortó antes de terminar...
    assert espera < 2                                       # ...poco después de pedirlo (las 52 restantes serían 13 tandas de 100 ms)
    assert verificar_conteo(r)                              # ...pero lo descargado se procesó y guardó entero
    assert multiprocessing.active_children() == []
    con = conectar(db)
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert con.execute("SELECT COUNT(*) FROM precio").fetchone()[0] == r.etapas["escritura"]["salidas"]
    con.close()


@pytest.mark.skipif(sys.platform != "win32", reason="usa CTRL_BREAK_EVENT de Windows")
def test_ctrl_c_real_en_la_cli(tmp_path):
    """Una interrupción de verdad (la señal que manda Windows) contra `python -m canasta ingesta`."""
    db = tmp_path / "c.db"
    servidor = ServidorEnHilo(ConfigMock(n=200, latencia_ms=100, productos=30))
    with servidor as url:
        proc = subprocess.Popen(
            [sys.executable, "-m", "canasta", "--db", str(db), "ingesta", "--fuente", "mock", "--url", url,
             "--procesos", "2", "--concurrencia", "2"],
            cwd=RAIZ, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            # Sin esto, con la salida redirigida el hijo escribe en la codificación de Windows (cp1252).
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        # Se interrumpe cuando ya está descargando (el manejador de la señal ya está instalado),
        # no tras un tiempo fijo: el arranque varía según la carga de la máquina.
        limite = time.perf_counter() + 30
        while servidor.pedidos_atendidos() < 10 and time.perf_counter() < limite:
            time.sleep(0.05)
        os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
        salida, _ = proc.communicate(timeout=30)
    assert proc.returncode == 0, salida
    assert "Ingesta interrumpida" in salida, salida
    assert "conteo OK" in salida, salida
    con = conectar(db)
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()


def test_indice_caido_termina_con_mensaje(tmp_path):
    with pytest.raises(RuntimeError, match="python -m mock_server"):
        coordinador.ejecutar(Fuente.mock("http://127.0.0.1:9"), tmp_path / "c.db", procesos=1,
                             descargas=ConfigDescargas(timeout=1))
    assert multiprocessing.active_children() == []


def test_reintenta_si_el_pool_no_arranca(sepa_zip, tmp_path, monkeypatch, caplog):
    """En Windows, a veces un proceso del pool muere al arrancar (WinError 6 en la cola de tareas),
    sobre todo la primera vez después de cambiar el código. Como todavía no se procesó nada,
    se descarta ese pool y se crea otro."""
    real, llamadas = coordinador._arrancar_pool, []

    async def falla_la_primera_vez(pool, procesos):
        llamadas.append(pool)
        if len(llamadas) == 1:
            raise BrokenProcessPool("simulado")
        await real(pool, procesos)

    monkeypatch.setattr(coordinador, "_arrancar_pool", falla_la_primera_vez)
    r = coordinador.ejecutar(Fuente.archivo(sepa_zip), tmp_path / "c.db", zona=Zona(), procesos=2)
    assert verificar_conteo(r) and not r.interrumpido
    assert len(llamadas) == 2 and llamadas[0] is not llamadas[1]
    assert "no arrancó" in caplog.text
    assert multiprocessing.active_children() == []
    s = secuencial.ejecutar(Fuente.archivo(sepa_zip), tmp_path / "s.db", zona=Zona())
    assert _huella(tmp_path / "s.db") == _huella(tmp_path / "c.db")


def test_si_el_pool_nunca_arranca_termina_con_error(sepa_zip, tmp_path, monkeypatch):
    async def siempre_falla(pool, procesos):
        raise BrokenProcessPool("simulado")

    monkeypatch.setattr(coordinador, "_arrancar_pool", siempre_falla)
    with pytest.raises(BrokenProcessPool):
        coordinador.ejecutar(Fuente.archivo(sepa_zip), tmp_path / "c.db", zona=Zona(), procesos=1)
    assert multiprocessing.active_children() == []
