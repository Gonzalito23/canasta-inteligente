"""T19: un problema real, provocado antes y después de corregirlo: Ctrl+C rompía el pool de procesos.

En Windows, Ctrl+C (o Ctrl+Break) llega a todos los procesos de la consola, también a los del
ProcessPoolExecutor. Si esos procesos no ignoran la señal, mueren en el acto: el principal se
entera recién cuando quiere usarlos (BrokenProcessPool), el apagado ordenado no llega a guardar lo
que estaba en curso y la ingesta termina con un error en vez de "conteo OK".

La corrección (coordinador._inicializar_proceso) hace que cada proceso del pool ignore la señal
y espere en una barrera hasta que todos lo hicieron; la interrupción la maneja solo el principal.

    python benchmarks/problema_ctrl_c.py           # 3 corridas de cada caso -> resultados/t19_ctrl_c.csv

Cada corrida levanta el mock, lanza `ingesta --fuente mock` en un grupo de procesos propio y,
cuando ya va descargando, le manda CTRL_BREAK_EVENT (lo mismo que Ctrl+C para la consola).
"Antes" reemplaza el pool por uno sin el inicializador; "después" es el código actual. Solo Windows.
"""
import argparse
import csv
import multiprocessing
import os
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))   # para importar `canasta` y `mock_server`

from benchmarks import comun  # noqa: E402
from canasta.db.conexion import conectar  # noqa: E402
from mock_server.app import ConfigMock, ServidorEnHilo  # noqa: E402

CASOS = ("antes", "despues")
REPETICIONES = 3
MOCK = ConfigMock(n=200, latencia_ms=100, productos=30)
PEDIDOS_ANTES_DE_INTERRUMPIR = 10
COLUMNAS = ("caso", "corrida", "codigo_salida", "conteo_ok", "pool_roto", "segundos_hasta_terminar",
            "precios_guardados", "base_sana")


def _pool_sin_inicializador(procesos: int) -> ProcessPoolExecutor:
    """El pool de antes de la corrección: sus procesos no ignoran Ctrl+C."""
    return ProcessPoolExecutor(max_workers=procesos, mp_context=multiprocessing.get_context("spawn"))


def ingesta(caso: str, argv: list[str]) -> None:
    """Corre la CLI de ingesta; en el caso "antes", con el pool sin la corrección."""
    from canasta import cli
    from canasta.pipeline import coordinador
    if caso == "antes":
        coordinador._crear_pool = _pool_sin_inicializador
    cli.main(argv)


def interrumpir(caso: str, carpeta: Path, corrida: int = 1, procesos: int = 2) -> dict:
    """Una corrida: lanza la ingesta, la interrumpe cuando ya descarga y mide cómo terminó."""
    db = carpeta / f"{caso}-{corrida}.db"
    servidor = ServidorEnHilo(MOCK)
    with servidor as url:
        proc = subprocess.Popen(
            [sys.executable, __file__, "--caso", caso, "--", "--db", str(db), "ingesta", "--fuente", "mock",
             "--url", url, "--procesos", str(procesos), "--concurrencia", "2"],
            cwd=RAIZ, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        limite = time.perf_counter() + 60
        while servidor.pedidos_atendidos() < PEDIDOS_ANTES_DE_INTERRUMPIR and time.perf_counter() < limite:
            time.sleep(0.05)
        t0 = time.perf_counter()
        os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
        try:
            salida, _ = proc.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            salida, _ = proc.communicate()
        segundos = time.perf_counter() - t0
    precios, sana = 0, False
    if db.exists():
        con = conectar(db)
        try:
            sana = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            precios = con.execute("SELECT COUNT(*) FROM precio").fetchone()[0]
        finally:
            con.close()
    return {"caso": caso, "corrida": corrida, "codigo_salida": proc.returncode, "conteo_ok": "conteo OK" in salida,
            "pool_roto": "BrokenProcessPool" in salida or "terminated abruptly" in salida,
            "segundos_hasta_terminar": round(segundos, 2), "precios_guardados": precios, "base_sana": sana,
            "salida": salida}


def correr(salida: Path = comun.RESULTADOS, repeticiones: int = REPETICIONES) -> list[dict]:
    """Las corridas de los dos casos; guarda la tabla en `salida/t19_ctrl_c.csv`."""
    filas = []
    with tempfile.TemporaryDirectory() as tmp:
        for caso in CASOS:
            for i in range(1, repeticiones + 1):
                filas.append(interrumpir(caso, Path(tmp), i))
    salida.mkdir(parents=True, exist_ok=True)
    with (salida / "t19_ctrl_c.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS, extrasaction="ignore")
        w.writeheader()
        w.writerows(filas)
    return filas


def main() -> None:
    p = argparse.ArgumentParser(prog="problema_ctrl_c")
    p.add_argument("--caso", choices=CASOS, help="(interno) corre la ingesta en este proceso")
    p.add_argument("--repeticiones", type=int, default=REPETICIONES)
    p.add_argument("resto", nargs=argparse.REMAINDER)
    args = p.parse_args()
    if args.caso:
        ingesta(args.caso, [a for a in args.resto if a != "--"])
        return
    if sys.platform != "win32":
        raise SystemExit("Este experimento usa CTRL_BREAK_EVENT: solo corre en Windows.")
    for f in correr(repeticiones=args.repeticiones):
        print(f"{f['caso']:<8} corrida {f['corrida']}: salida={f['codigo_salida']} conteo_ok={f['conteo_ok']} "
              f"pool_roto={f['pool_roto']} {f['segundos_hasta_terminar']} s, {f['precios_guardados']} precios, "
              f"base_sana={f['base_sana']}")


if __name__ == "__main__":   # obligatorio en Windows (spawn)
    main()
