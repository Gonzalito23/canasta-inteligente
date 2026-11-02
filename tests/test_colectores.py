"""T7: colectores asíncronos contra el servidor mock real (en un hilo propio)."""
import asyncio
import time

import pytest

from canasta.config import ConfigDescargas
from canasta.models import Descarga, Fallido, Pedido, Reporte
from canasta.pipeline.colectores import (
    Colector, crear_sesion, descargar_en_serie, descargar_todos, listar_mock,
)
from mock_server.app import ConfigMock, ServidorEnHilo


def _cfg(**kw) -> ConfigDescargas:
    base = dict(concurrencia=8, max_por_dominio=8, reintentos=3, backoff_base=0.01, timeout=2)
    return ConfigDescargas(**(base | kw))


def _mock(**kw) -> ServidorEnHilo:
    return ServidorEnHilo(ConfigMock(**({"n": 6, "latencia_ms": 0, "productos": 20} | kw)))


async def _bajar(url: str, cfg: ConfigDescargas) -> tuple[list[Descarga], Reporte, float]:
    reporte, recibidas = Reporte(), []

    async def entregar(d: Descarga) -> None:
        recibidas.append(d)

    async with crear_sesion(cfg) as sesion:
        pedidos = await listar_mock(sesion, url)
        t0 = time.perf_counter()
        await descargar_todos(Colector(sesion, reporte, cfg), pedidos, entregar, cfg.concurrencia)
    return recibidas, reporte, time.perf_counter() - t0


async def test_descarga_todo():
    with _mock(n=10) as url:
        recibidas, reporte, _ = await _bajar(url, _cfg())
    assert sorted(d.nombre for d in recibidas) == sorted(f"{i}.zip" for i in range(10))
    assert all(d.datos and d.fecha == "2026-10-28" for d in recibidas)
    assert reporte.etapas["descargas"] == {"entradas": 10, "salidas": 10}
    assert reporte.cuadra()


async def test_concurrencia_reduce_el_tiempo():
    with _mock(n=8, latencia_ms=100) as url:
        _, _, de_a_uno = await _bajar(url, _cfg(concurrencia=1))
        _, _, juntos = await _bajar(url, _cfg(concurrencia=8))
    assert de_a_uno >= 0.75          # 8 × 100 ms, uno detrás de otro
    assert juntos < 0.4              # ~100 ms: las esperas se superponen


async def test_semaforo_por_dominio_limita():
    with _mock(n=8, latencia_ms=100) as url:
        _, _, dt = await _bajar(url, _cfg(concurrencia=8, max_por_dominio=2))
    assert dt >= 0.36                # 8 trabajadores, pero de a 2 al mismo servidor: 4 tandas de 100 ms


async def test_reintenta_hasta_lograrlo():
    with _mock(n=5, fallas_iniciales=2) as url:
        recibidas, reporte, _ = await _bajar(url, _cfg(reintentos=3))
    assert len(recibidas) == 5 and not reporte.fallidos
    assert reporte.etapas["descargas"]["reintentos"] == 10        # 2 por sucursal
    assert reporte.etapas["descargas"]["salidas"] == 5


async def test_agota_reintentos_y_registra_fallidos():
    with _mock(n=5, fallas_iniciales=9) as url:
        recibidas, reporte, _ = await _bajar(url, _cfg(reintentos=2))
    assert recibidas == []
    assert reporte.etapas["descargas"] == {"entradas": 5, "salidas": 0, "descarte_http_503": 5, "reintentos": 10}
    assert {(f.motivo, f.intentos) for f in reporte.fallidos} == {("http_503", 3)}
    assert reporte.cuadra()


async def test_backoff_exponencial():
    with _mock(n=1, fallas_iniciales=3) as url:
        _, _, dt = await _bajar(url, _cfg(reintentos=3, backoff_base=0.1))
    assert dt >= 0.65                # esperas de 0,1 + 0,2 + 0,4 s


async def test_404_no_se_reintenta():
    with _mock() as url:
        reporte = Reporte()
        async with crear_sesion(_cfg()) as sesion:
            r = await Colector(sesion, reporte, _cfg()).descargar(Pedido(f"{url}/sucursal/99.zip", "x", "99.zip"))
    assert r == Fallido(f"{url}/sucursal/99.zip", "http_404", 1)
    assert "reintentos" not in reporte.etapas["descargas"]


async def test_timeout():
    with _mock(latencia_ms=500) as url:
        reporte = Reporte()
        cfg = _cfg(timeout=0.1, reintentos=1)
        async with crear_sesion(cfg) as sesion:
            r = await Colector(sesion, reporte, cfg).descargar(Pedido(f"{url}/sucursal/0.zip", "x", "0.zip"))
    assert (r.motivo, r.intentos) == ("timeout", 2)


async def test_indice_inaccesible_da_mensaje_claro():
    async with crear_sesion(_cfg(timeout=1)) as sesion:
        with pytest.raises(RuntimeError, match="python -m mock_server"):
            await listar_mock(sesion, "http://127.0.0.1:9")


async def test_contrapresion_acota_lo_descargado_sin_procesar():
    """Con la cola llena y nadie consumiendo, los colectores dejan de descargar (RNF-2.2)."""
    cfg = _cfg(concurrencia=2)
    with _mock(n=20) as url:
        reporte, cola = Reporte(), asyncio.Queue(maxsize=1)
        async with crear_sesion(cfg) as sesion:
            pedidos = await listar_mock(sesion, url)
            tarea = asyncio.create_task(descargar_todos(Colector(sesion, reporte, cfg), pedidos, cola.put, 2))
            await asyncio.sleep(0.3)
            # 1 en la cola + 1 retenida por cada trabajador esperando para encolar
            assert reporte.etapas["descargas"]["salidas"] <= 1 + cfg.concurrencia
            while not tarea.done() or not cola.empty():   # ahora sí se consume: termina todo
                try:
                    await asyncio.wait_for(cola.get(), 0.2)
                except TimeoutError:
                    pass
    assert reporte.etapas["descargas"]["salidas"] == 20


def test_descargar_en_serie_usa_el_mismo_colector():
    with _mock(n=4, fallas_iniciales=1) as url:
        reporte = Reporte()
        descargas = list(descargar_en_serie(url, reporte, _cfg()))
    assert [d.nombre for d in descargas] == ["0.zip", "1.zip", "2.zip", "3.zip"]   # en orden
    assert reporte.etapas["descargas"] == {"entradas": 4, "salidas": 4, "reintentos": 4}
