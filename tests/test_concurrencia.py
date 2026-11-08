"""T18: corrección bajo concurrencia. Los contadores no pierden cuentas aunque muchas tareas y
procesos trabajen a la vez (RNF-1.7, RNF-3.1, RNF-5.2)."""
import asyncio

from canasta.config import ConfigDescargas
from canasta.models import Fuente, Reporte, total_descartes
from canasta.pipeline import coordinador, secuencial
from canasta.pipeline.colectores import Colector, crear_sesion, descargar_en_serie, descargar_todos, listar_mock
from canasta.pipeline.trabajo import verificar_conteo
from canasta.zona import Zona
from mock_server.app import ConfigMock, ServidorEnHilo

# Muchas sucursales con errores (y por lo tanto reintentos) y 40 descargas a la vez sobre un mismo
# contador: es donde una actualización perdida se notaría.
MOCK = ConfigMock(n=120, latencia_ms=5, jitter_ms=5, productos=5, tasa_error=0.3)
CFG = ConfigDescargas(concurrencia=40, max_por_dominio=40, reintentos=2, backoff_base=0.001, timeout=10)


async def test_contador_sin_carrera():
    """40 corrutinas suman sobre el mismo contador de "descargas". Cada pedido que recibió el servidor
    tiene que estar contado una sola vez (como entrada o como reintento), y las cuentas tienen que
    ser las mismas que bajando de a uno."""
    reporte, entregadas = Reporte(), []

    async def entregar(descarga):
        entregadas.append(descarga)

    with ServidorEnHilo(MOCK) as servidor_url:
        async with crear_sesion(CFG) as sesion:
            pedidos = await listar_mock(sesion, servidor_url)
            await descargar_todos(Colector(sesion, reporte, CFG), pedidos, entregar, CFG.concurrencia)
    c = reporte.etapa("descargas")
    assert c["entradas"] == MOCK.n
    assert c["salidas"] == len(entregadas) == MOCK.n - len(reporte.fallidos)
    assert total_descartes(c) == len(reporte.fallidos) > 0
    assert c["reintentos"] > 0

    en_serie = Reporte()
    with ServidorEnHilo(MOCK) as url:   # la versión en serie usa su propio event loop: va en otro hilo
        en_orden = await asyncio.to_thread(lambda: list(descargar_en_serie(url, en_serie, CFG)))
    assert len(en_orden) == len(entregadas)
    assert en_serie.etapa("descargas") == c       # el mock falla en los mismos pedidos: mismas cuentas


async def test_cada_pedido_al_servidor_se_cuenta_una_vez():
    """Los errores del mock son 503 (no timeouts), así que cada intento llega al servidor: lo que
    contó el servidor tiene que coincidir con entradas + reintentos del cliente."""
    reporte = Reporte()
    servidor = ServidorEnHilo(MOCK)
    with servidor as url:
        async with crear_sesion(CFG) as sesion:
            pedidos = await listar_mock(sesion, url)

            async def descartar(_):
                pass

            await descargar_todos(Colector(sesion, reporte, CFG), pedidos, descartar, CFG.concurrencia)
        atendidos = servidor.pedidos_atendidos()
    c = reporte.etapa("descargas")
    assert atendidos == c["entradas"] + c["reintentos"]


def test_contador_sin_carrera_en_procesos(sepa_zip, tmp_path):
    """4 procesos, lotes de una fila y colas de un lugar (la mayor cantidad posible de entregas y
    esperas): cada empresa vuelve con su propio Reporte y solo el escritor los suma, así que las
    cuentas son exactamente las del modo secuencial."""
    fuente = Fuente.archivo(sepa_zip)
    s = secuencial.ejecutar(fuente, tmp_path / "s.db", zona=Zona())
    c = coordinador.ejecutar(fuente, tmp_path / "c.db", zona=Zona(), procesos=4, tam_lote=1, tam_cola=1)
    assert c.etapas == s.etapas
    assert verificar_conteo(c) and not c.interrumpido
