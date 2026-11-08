"""Pipeline concurrente (T8): colas acotadas, centinelas, TaskGroup y apagado ordenado.

    productor ──cola_descargas──▶ N procesadores ──cola_resultados──▶ escritor único ──▶ SQLite
    (colectores asyncio            (cada uno manda una empresa        (un hilo propio:
     o listado del ZIP)             al ProcessPoolExecutor)            SQLite es bloqueante)

- Contrapresión: las dos colas tienen `maxsize`. Si el escritor se atrasa, los procesadores
  esperan para entregar, el productor espera para encolar y los colectores dejan de descargar.
- Centinelas: el productor encola un FIN por procesador; cada procesador, al recibirlo, encola
  un FIN para el escritor; el escritor termina cuando recibió los N.
- Apagado ordenado: al activarse `parar` (Ctrl+C) el productor deja de producir y manda los FIN;
  todo lo que ya estaba en curso se termina de procesar y guardar. Un segundo Ctrl+C corta.
- Las unidades de trabajo son las mismas del modo secuencial (`trabajo.py`).
- Al terminar la ingesta, el matching reparte sus chunks entre los mismos procesos del pool.
"""
import asyncio
import logging
import multiprocessing
import signal
import threading
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from canasta.config import (
    DB_PATH, INTENTOS_ARRANQUE_POOL, N_PROCESOS, TAM_CHUNK_MATCHING, TAM_COLA, TAM_LOTE, UMBRAL_SIMILITUD,
    ConfigDescargas,
)
from canasta.db.conexion import conectar, init_db
from canasta.models import FIN, Fuente, Reporte
from canasta.pipeline.colectores import Colector, crear_sesion, descargar_todos, listar_mock
from canasta.pipeline.escritor import Escritor
from canasta.pipeline.matching import crear_tareas, vincular_lote
from canasta.pipeline.parsers import listar_archivo
from canasta.pipeline.trabajo import (
    escribir_resultado, guardar_matching, leer_para_matching, procesar_empresa, registrar_reporte,
)
from canasta.zona import Zona

log = logging.getLogger(__name__)

# En Windows, Ctrl+C llega como SIGINT; Ctrl+Break (y la señal que usan los tests) como SIGBREAK.
_SENALES = tuple(s for s in (signal.SIGINT, getattr(signal, "SIGBREAK", None)) if s is not None)
_TIMEOUT_ARRANQUE = 60   # segundos máximos para que arranquen todos los procesos del pool
# En Windows, a veces un proceso muere al arrancar con "WinError 6" en la cola de tareas del pool
# (pasa sobre todo la primera vez después de cambiar el código). Como todavía no se procesó nada,
# se descarta ese pool y se crea otro (hasta INTENTOS_ARRANQUE_POOL veces).


def _inicializar_proceso(listos: threading.Barrier) -> None:
    """Inicializador de cada proceso del pool.

    En Windows, Ctrl+C llega a todos los procesos de la consola, también a los del pool. Cada uno
    ignora la señal (la interrupción la maneja solo el principal, que decide qué terminar) y después
    espera en la barrera hasta que todos lo hicieron: un proceso que todavía no ignora la señal
    moriría con el Ctrl+C y rompería el pool entero (BrokenProcessPool).
    """
    for s in _SENALES:
        signal.signal(s, signal.SIG_IGN)
    listos.wait()


def _listo() -> None:
    """Tarea vacía: cuando termina una, todos los procesos ya pasaron la barrera del inicializador."""


def _crear_pool(procesos: int) -> ProcessPoolExecutor:
    ctx = multiprocessing.get_context("spawn")
    listos = ctx.Barrier(procesos, timeout=_TIMEOUT_ARRANQUE)
    return ProcessPoolExecutor(max_workers=procesos, mp_context=ctx,
                               initializer=_inicializar_proceso, initargs=(listos,))


async def _arrancar_pool(pool: ProcessPoolExecutor, procesos: int) -> None:
    # El pool crea un proceso por cada tarea que no encuentra uno libre: N tareas -> N procesos.
    loop = asyncio.get_running_loop()
    await asyncio.gather(*(loop.run_in_executor(pool, _listo) for _ in range(procesos)))


async def _producir(fuente: Fuente, cola: asyncio.Queue, consumidores: int, reporte: Reporte,
                    cfg: ConfigDescargas, parar: asyncio.Event) -> None:
    log.info("Productor: inicio (%s %s)", fuente.tipo, fuente.ubicacion)
    if fuente.tipo == "archivo":
        for descarga in await asyncio.to_thread(listar_archivo, fuente.ubicacion):
            if parar.is_set():
                break
            await cola.put(descarga)
    else:
        async with crear_sesion(cfg) as sesion:
            pedidos = await listar_mock(sesion, fuente.ubicacion)
            await descargar_todos(Colector(sesion, reporte, cfg), pedidos, cola.put, cfg.concurrencia, parar)
    for _ in range(consumidores):
        await cola.put(FIN)
    log.info("Productor: fin%s", " (interrumpido)" if parar.is_set() else "")


async def _procesar(entrada: asyncio.Queue, salida: asyncio.Queue, pool: ProcessPoolExecutor,
                    zona: Zona | None, tam_lote: int) -> None:
    loop = asyncio.get_running_loop()
    empresas = 0
    while (descarga := await entrada.get()) is not FIN:
        resultado = await loop.run_in_executor(pool, procesar_empresa, descarga, zona, tam_lote)
        await salida.put(resultado)
        empresas += 1
    await salida.put(FIN)
    log.debug("Procesador: fin, %d empresas", empresas)


def _cerrar(escritor: Escritor) -> None:
    """Corre en el hilo del escritor: confirma lo pendiente (empresas completas) y cierra."""
    try:
        escritor.confirmar()
    finally:
        escritor.con.close()


async def _escribir(entrada: asyncio.Queue, productores: int, escritor: Escritor,
                    hilo: ThreadPoolExecutor, reporte: Reporte) -> None:
    loop = asyncio.get_running_loop()
    log.info("Escritor: inicio")
    fines = 0
    while fines < productores:
        resultado = await entrada.get()
        if resultado is FIN:
            fines += 1
            continue
        reporte.sumar(resultado.reporte)
        contador = await loop.run_in_executor(hilo, escribir_resultado, escritor, resultado)
        reporte.etapa("escritura").update(contador)
    log.info("Escritor: fin, %d filas", reporte.etapa("escritura")["salidas"])


async def _unificar(pool: ProcessPoolExecutor, escritor: Escritor, hilo: ThreadPoolExecutor,
                    umbral: float, tam_chunk: int) -> Counter:
    """Matching: lee y guarda en el hilo del escritor; los chunks se comparan en el pool (RF-5.3)."""
    loop = asyncio.get_running_loop()
    productos = await loop.run_in_executor(hilo, leer_para_matching, escritor.con)
    tareas = crear_tareas(productos, tam_chunk)
    log.debug("Matching: %d chunks de hasta %d productos", len(tareas), tam_chunk)
    resultados = await asyncio.gather(
        *(loop.run_in_executor(pool, vincular_lote, lote, candidatos, umbral) for lote, candidatos in tareas))
    return await loop.run_in_executor(hilo, guardar_matching, escritor, productos, resultados)


async def ejecutar_async(
    fuente: Fuente,
    db_path: Path = DB_PATH,
    zona: Zona | None = None,
    procesos: int = N_PROCESOS,
    tam_lote: int = TAM_LOTE,
    tam_cola: int = TAM_COLA,
    descargas: ConfigDescargas = ConfigDescargas(),
    umbral: float = UMBRAL_SIMILITUD,
    tam_chunk_matching: int = TAM_CHUNK_MATCHING,
    parar: asyncio.Event | None = None,
) -> Reporte:
    """Ingesta concurrente y matching. Deja en la base lo mismo que `secuencial.ejecutar` (RF-7.1)."""
    parar = parar or asyncio.Event()
    init_db(db_path)
    reporte = Reporte()
    loop = asyncio.get_running_loop()
    log.info("Ingesta concurrente: inicio, %d procesos", procesos)
    t0 = time.perf_counter()
    cola_descargas: asyncio.Queue = asyncio.Queue(maxsize=tam_cola)
    cola_resultados: asyncio.Queue = asyncio.Queue(maxsize=tam_cola)
    # Un solo hilo para SQLite: la conexión se crea, se usa y se cierra siempre en ese hilo.
    hilo_escritor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="escritor")
    pool = escritor = None
    try:
        escritor = await loop.run_in_executor(hilo_escritor, lambda: Escritor(conectar(db_path)))
        for intento in range(1, INTENTOS_ARRANQUE_POOL + 1):
            pool = _crear_pool(procesos)
            try:
                await _arrancar_pool(pool, procesos)
                break
            except BrokenProcessPool:
                pool.shutdown(wait=True, cancel_futures=True)
                if parar.is_set():
                    # Interrumpido mientras los procesos arrancaban: no se llegó a procesar nada.
                    log.warning("Interrupción durante el arranque: no se procesó nada.")
                    return reporte
                if intento == INTENTOS_ARRANQUE_POOL:
                    raise
                log.warning("El pool de procesos no arrancó (intento %d de %d): creo otro.",
                            intento, INTENTOS_ARRANQUE_POOL)
        async with asyncio.TaskGroup() as tg:
            tg.create_task(_producir(fuente, cola_descargas, procesos, reporte, descargas, parar))
            for _ in range(procesos):
                tg.create_task(_procesar(cola_descargas, cola_resultados, pool, zona, tam_lote))
            tg.create_task(_escribir(cola_resultados, procesos, escritor, hilo_escritor, reporte))
        if parar.is_set():
            log.warning("Ingesta interrumpida: no se hace el matching (queda el de la ingesta anterior).")
        else:
            reporte.etapa("matching").update(
                await _unificar(pool, escritor, hilo_escritor, umbral, tam_chunk_matching))
    except* RuntimeError as grupo:
        raise grupo.exceptions[0] from None   # p. ej. el índice no responde: mensaje claro, sin traza de grupo
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)
        if escritor is not None:
            await loop.run_in_executor(hilo_escritor, _cerrar, escritor)
        hilo_escritor.shutdown(wait=True)
        reporte.interrumpido = parar.is_set()
        reporte.segundos = round(time.perf_counter() - t0, 2)
    registrar_reporte(reporte, "concurrente")
    return reporte


def ejecutar(fuente: Fuente, db_path: Path = DB_PATH, zona: Zona | None = None, **opciones) -> Reporte:
    """Punto de entrada sincrónico: corre el pipeline y convierte Ctrl+C en un apagado ordenado."""

    async def principal() -> Reporte:
        parar = asyncio.Event()
        loop = asyncio.get_running_loop()

        def al_interrumpir(signum, frame) -> None:
            if parar.is_set():
                raise KeyboardInterrupt   # segunda vez: cortar ya
            log.warning("Interrupción recibida: termino lo que está en curso y cierro "
                        "(Ctrl+C otra vez para cortar sin esperar).")
            loop.call_soon_threadsafe(parar.set)

        anteriores = {s: signal.signal(s, al_interrumpir) for s in _SENALES}
        try:
            return await ejecutar_async(fuente, db_path, zona, parar=parar, **opciones)
        finally:
            for s, manejador in anteriores.items():
                signal.signal(s, manejador)

    return asyncio.run(principal())
