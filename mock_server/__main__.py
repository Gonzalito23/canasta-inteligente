"""python -m mock_server --n 500 --latencia-ms 200"""
import argparse
from pathlib import Path

from aiohttp import web

from canasta.config import DB_PATH
from mock_server.app import CATALOGO, ConfigMock, crear_app


def main() -> None:
    p = argparse.ArgumentParser(prog="mock_server")
    p.add_argument("--puerto", type=int, default=8080)
    p.add_argument("--n", type=int, default=100, help="cantidad de endpoints (sucursales)")
    p.add_argument("--latencia-ms", type=float, default=200)
    p.add_argument("--jitter-ms", type=float, default=0)
    p.add_argument("--tasa-error", type=float, default=0.0, help="probabilidad de 503, entre 0 y 1")
    p.add_argument("--fallas-iniciales", type=int, default=0, help="cada sucursal responde 503 a sus primeros K pedidos")
    p.add_argument("--productos", type=int, default=2000)
    p.add_argument("--semilla", type=int, default=42)
    p.add_argument("--db", type=Path, default=DB_PATH, help="catálogo real; si no existe, sintético")
    a = p.parse_args()
    cfg = ConfigMock(n=a.n, latencia_ms=a.latencia_ms, jitter_ms=a.jitter_ms, tasa_error=a.tasa_error,
                     fallas_iniciales=a.fallas_iniciales, productos=a.productos, semilla=a.semilla,
                     db=a.db, precalentar=True)
    app = crear_app(cfg)
    origen = "base real" if a.db.exists() else "sintético"
    print(f"Mock: {cfg.n} sucursales, {len(app[CATALOGO])} productos ({origen}), "
          f"latencia {cfg.latencia_ms}±{cfg.jitter_ms} ms, errores {cfg.tasa_error:.0%}, "
          f"fallas iniciales {cfg.fallas_iniciales}", flush=True)
    web.run_app(app, host="127.0.0.1", port=a.puerto)


if __name__ == "__main__":
    main()
