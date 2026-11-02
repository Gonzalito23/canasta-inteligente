import asyncio
import time

import aiohttp
from aiohttp.test_utils import TestServer

from canasta.models import Reporte, total_descartes
from canasta.pipeline.normalizacion import normalizar_lote
from canasta.pipeline.parsers import parsear_empresa
from canasta.zona import Zona
from mock_server.app import ConfigMock, crear_app, generar_zip, cargar_catalogo


async def _servidor(**kw):
    srv = TestServer(crear_app(ConfigMock(productos=50, **kw)))
    await srv.start_server()
    return srv


async def test_indice_y_descarga_parseable():
    srv = await _servidor(n=3, latencia_ms=0)
    try:
        async with aiohttp.ClientSession() as s:
            indice = await (await s.get(srv.make_url("/indice"))).json()
            assert len(indice["endpoints"]) == 3
            datos = await (await s.get(srv.make_url(indice["endpoints"][1]))).read()
    finally:
        await srv.close()

    reporte = Reporte()
    comercios, filas = parsear_empresa(indice["fecha"], datos, Zona(), reporte)
    assert len(comercios) == 1                        # la sucursal mock cae dentro de Mar del Plata
    normalizadas, c_norm = normalizar_lote(list(filas))
    assert 30 < len(normalizadas) <= 50              # ~10 % de faltantes
    assert total_descartes(c_norm) == 0 and total_descartes(reporte.etapa("lectura")) == 0
    assert all(f.unidad in {"kg", "l"} for f in normalizadas)


async def test_latencia_se_respeta_y_es_concurrente():
    srv = await _servidor(n=10, latencia_ms=200)
    try:
        async with aiohttp.ClientSession() as s:
            t0 = time.perf_counter()
            r = await asyncio.gather(*(s.get(srv.make_url(f"/sucursal/{i}.zip")) for i in range(10)))
            dt = time.perf_counter() - t0
    finally:
        await srv.close()
    assert all(x.status == 200 for x in r)
    # 10 pedidos simultáneos tardan ~1 latencia, no 10 (margen por la resolución del reloj de Windows)
    assert 0.18 <= dt < 1.0


async def test_errores_simulados_y_404():
    srv = await _servidor(n=5, latencia_ms=0, tasa_error=1.0)
    try:
        async with aiohttp.ClientSession() as s:
            assert (await s.get(srv.make_url("/sucursal/0.zip"))).status == 503
            assert (await s.get(srv.make_url("/sucursal/99.zip"))).status == 404
    finally:
        await srv.close()


def test_determinista():
    cfg = ConfigMock(productos=50)
    cat = cargar_catalogo(cfg)
    assert generar_zip(cfg, cat, 7) == generar_zip(cfg, cat, 7)
    assert generar_zip(cfg, cat, 7) != generar_zip(cfg, cat, 8)
