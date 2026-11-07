"""Etapa 1: descargas concurrentes con asyncio + aiohttp (T7).

Descargar es esperar la red, no calcular: con asyncio un solo hilo atiende cientos de esperas
a la vez (RNF-2.1). Cada pedido pasa por:

- un Semaphore por dominio, que limita los pedidos simultáneos a un mismo servidor;
- un timeout por pedido;
- reintentos con backoff exponencial ante timeouts, errores de conexión, 429 y 5xx;
  los demás errores HTTP (404, 403, ...) no se reintentan.

Lo que no se logra descargar se registra como `Fallido` y la ingesta sigue con el resto (RF-1.3).
Todo se cuenta en la etapa "descargas" del Reporte: entradas, salidas, descarte_<motivo>
y, aparte, la cantidad de reintentos.
"""
import asyncio
import logging
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from urllib.parse import urlsplit

import aiohttp

from canasta.config import ConfigDescargas
from canasta.models import Descarga, Fallido, Pedido, Reporte, contador_etapa

log = logging.getLogger(__name__)


def crear_sesion(cfg: ConfigDescargas) -> aiohttp.ClientSession:
    # Sin tope en el conector: los límites los ponen los trabajadores y el Semaphore por dominio.
    return aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0),
                                 timeout=aiohttp.ClientTimeout(total=cfg.timeout))


async def listar_mock(sesion: aiohttp.ClientSession, base_url: str) -> list[Pedido]:
    """Pedidos a partir del /indice del servidor."""
    try:
        async with sesion.get(f"{base_url}/indice") as r:
            r.raise_for_status()
            indice = await r.json()
    except (aiohttp.ClientError, TimeoutError) as e:
        raise RuntimeError(
            f"No se pudo leer el índice de {base_url} ({e.__class__.__name__}). "
            "¿Está corriendo el servidor? Levantalo con: python -m mock_server"
        ) from e
    log.info("Índice de %s: %d sucursales", base_url, len(indice["endpoints"]))
    return [Pedido(url=f"{base_url}{ruta}", fecha=indice["fecha"], nombre=ruta.rsplit("/", 1)[-1])
            for ruta in indice["endpoints"]]


def _reintentable(status: int) -> bool:
    return status == 429 or status >= 500


class Colector:
    def __init__(self, sesion: aiohttp.ClientSession, reporte: Reporte, cfg: ConfigDescargas):
        self.sesion = sesion
        self.reporte = reporte
        self.cfg = cfg
        self._semaforos: defaultdict[str, asyncio.Semaphore] = defaultdict(
            lambda: asyncio.Semaphore(cfg.max_por_dominio))

    async def descargar(self, pedido: Pedido) -> Descarga | Fallido:
        contador = self.reporte.etapa("descargas")
        contador.update(contador_etapa(entradas=1))   # crea también "salidas" aunque nada se logre bajar
        semaforo = self._semaforos[urlsplit(pedido.url).netloc]
        motivo, intento = "", 0
        for intento in range(1, self.cfg.reintentos + 2):
            if intento > 1:
                contador["reintentos"] += 1
                # La espera va fuera del semáforo: un pedido que espera no ocupa lugar.
                await asyncio.sleep(self.cfg.backoff_base * 2 ** (intento - 2))
            try:
                async with semaforo, self.sesion.get(pedido.url) as r:
                    if r.status == 200:
                        datos = await r.read()
                        contador["salidas"] += 1
                        return Descarga(pedido.fecha, pedido.nombre, datos=datos)
                    motivo = f"http_{r.status}"
                    if not _reintentable(r.status):
                        break
            except TimeoutError:
                motivo = "timeout"
            except aiohttp.ClientError:
                motivo = "conexion"
        fallido = Fallido(pedido.url, motivo, intento)
        contador[f"descarte_{motivo}"] += 1
        self.reporte.fallidos.append(fallido)
        log.warning("No se pudo descargar %s: %s tras %d intentos", pedido.url, motivo, intento)
        return fallido


async def descargar_todos(
    colector: Colector,
    pedidos: list[Pedido],
    entregar: Callable[[Descarga], Awaitable[None]],
    concurrencia: int,
    parar: asyncio.Event | None = None,
) -> None:
    """Descarga los pedidos con `concurrencia` trabajadores y pasa cada Descarga a `entregar`.

    Si `entregar` es el `put` de una cola llena, el trabajador espera antes de tomar otro pedido:
    así lo descargado y sin procesar nunca supera `concurrencia` + tamaño de la cola
    (contrapresión, RNF-2.2). Con `parar` activado, no se toman pedidos nuevos.
    """
    pendientes = iter(pedidos)   # compartido: cada trabajador toma el siguiente libre

    async def trabajador() -> None:
        for pedido in pendientes:
            if parar is not None and parar.is_set():
                return
            resultado = await colector.descargar(pedido)
            if isinstance(resultado, Descarga):
                await entregar(resultado)

    async with asyncio.TaskGroup() as tg:
        for _ in range(max(1, min(concurrencia, len(pedidos)))):
            tg.create_task(trabajador())


async def _en_serie(base_url: str, reporte: Reporte, cfg: ConfigDescargas) -> AsyncIterator[Descarga]:
    async with crear_sesion(cfg) as sesion:
        colector = Colector(sesion, reporte, cfg)
        for pedido in await listar_mock(sesion, base_url):
            resultado = await colector.descargar(pedido)
            if isinstance(resultado, Descarga):
                yield resultado


def descargar_en_serie(base_url: str, reporte: Reporte, cfg: ConfigDescargas) -> Iterator[Descarga]:
    """Versión de a una descarga por vez, para la línea base secuencial.

    Usa el mismo Colector (mismos timeouts, reintentos y conteo); solo cambia que nunca hay
    dos pedidos en vuelo. Es un iterador común: la descarga siguiente se pide recién cuando
    se termina de procesar la anterior.
    """
    loop = asyncio.new_event_loop()
    serie = _en_serie(base_url, reporte, cfg)
    try:
        while True:
            try:
                yield loop.run_until_complete(anext(serie))
            except StopAsyncIteration:
                return
    finally:
        loop.run_until_complete(serie.aclose())
        loop.close()
