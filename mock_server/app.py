"""Servidor mock: N sucursales falsas con latencia configurable.

Cada endpoint devuelve un ZIP con el mismo formato que los ZIP por empresa de SEPA
(comercio.csv, sucursales.csv, productos.csv), así el parser real lo consume sin cambios.
Sirve para benchmarks reproducibles (sin ruido de internet) y para la demo sin conexión.

    GET /indice               -> {"fecha": ..., "endpoints": ["/sucursal/0.zip", ...]}
    GET /sucursal/{i}.zip     -> ZIP de la sucursal i (espera latencia ± jitter; puede fallar con 503)
    GET /salud                -> "ok"
"""
import asyncio
import io
import random
import sqlite3
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from aiohttp import web

from canasta.config import CENTRO

CADENAS = ["Toledo", "Supermercados DIA", "Disco", "Cooperativa Obrera", "Carrefour", "Vea", "Coto", "ChangoMas"]

ENC_COMERCIO = ("id_comercio|id_bandera|comercio_cuit|comercio_razon_social|comercio_bandera_nombre|"
                "comercio_bandera_url|comercio_ultima_actualizacion|comercio_version_sepa")
ENC_SUCURSALES = ("id_comercio|id_bandera|id_sucursal|sucursales_nombre|sucursales_tipo|sucursales_calle|"
                  "sucursales_numero|sucursales_latitud|sucursales_longitud|sucursales_observaciones|"
                  "sucursales_barrio|sucursales_codigo_postal|sucursales_localidad|sucursales_provincia")
ENC_PRODUCTOS = ("id_comercio|id_bandera|id_sucursal|id_producto|productos_ean|productos_descripcion|"
                 "productos_cantidad_presentacion|productos_unidad_medida_presentacion|productos_marca|"
                 "productos_precio_lista|productos_precio_referencia|productos_cantidad_referencia|"
                 "productos_unidad_medida_referencia|productos_precio_unitario_promo1|productos_leyenda_promo1|"
                 "productos_precio_unitario_promo2|productos_leyenda_promo2")


@dataclass(frozen=True)
class ConfigMock:
    n: int = 100                  # cantidad de endpoints (sucursales)
    latencia_ms: float = 200
    jitter_ms: float = 0
    tasa_error: float = 0.0       # probabilidad de responder 503 (para probar reintentos)
    productos: int = 2000         # productos por sucursal (antes de quitar faltantes)
    faltantes: float = 0.1        # fracción del catálogo que cada sucursal no tiene
    semilla: int = 42
    fecha: str = "2026-10-28"
    db: Path | None = None        # si existe, el catálogo sale de la base real
    precalentar: bool = False     # generar todos los ZIP al arrancar (para benchmarks)


# (ean, descripcion, marca, precio_base)
Producto = tuple[str, str, str, float]

CONFIG = web.AppKey("config", ConfigMock)
CATALOGO = web.AppKey("catalogo", list)


def cargar_catalogo(cfg: ConfigMock) -> list[Producto]:
    """Productos reales de la base si hay; si no, sintéticos. Siempre deterministas."""
    if cfg.db and Path(cfg.db).exists():
        con = sqlite3.connect(cfg.db)
        filas = con.execute("""
            SELECT pr.ean, pr.descripcion, COALESCE(pr.marca, ''), AVG(p.precio_lista)
            FROM producto pr JOIN precio p ON p.producto_id = pr.id
            WHERE pr.ean IS NOT NULL AND pr.unidad IS NOT NULL
            GROUP BY pr.id
            ORDER BY COUNT(*) DESC, pr.ean
            LIMIT ?""", (cfg.productos,)).fetchall()
        con.close()
        if filas:
            return [(e, d, m, round(p, 2)) for e, d, m, p in filas]
    rng = random.Random(cfg.semilla)
    tipos = [("ARROZ", "GRS", 1000), ("FIDEOS", "GRS", 500), ("LECHE", "LT", 1), ("ACEITE", "CC", 900),
             ("YERBA", "GRS", 1000), ("AZUCAR", "GRS", 1000), ("GASEOSA", "LTS", 2.25), ("GALLETITAS", "GRS", 300)]
    catalogo = []
    for k in range(cfg.productos):
        nombre, unidad, cant = tipos[k % len(tipos)]
        marca = f"MARCA{k % 37}"
        catalogo.append((f"779{k:010d}", f"{nombre} {marca} X {cant} {unidad}", marca, round(rng.uniform(500, 15000), 2)))
    return catalogo


def generar_zip(cfg: ConfigMock, catalogo: list[Producto], i: int) -> bytes:
    """ZIP de la sucursal i, en formato SEPA. Depende solo de (cfg, i): mismo pedido, mismos bytes."""
    rng = random.Random(f"{cfg.semilla}-{i}")
    id_comercio = 1000 + i % len(CADENAS)
    cadena = CADENAS[i % len(CADENAS)]
    lat = CENTRO[0] + rng.uniform(-0.05, 0.05)
    lon = CENTRO[1] + rng.uniform(-0.05, 0.05)
    factor_cadena = 0.9 + 0.2 * ((i % len(CADENAS)) / len(CADENAS))

    comercio = f"{ENC_COMERCIO}\n{id_comercio}|1|30000000000|{cadena} S.A. (mock)|{cadena}||{cfg.fecha}T05:00:00-03:00|1.0\n"
    sucursales = (f"{ENC_SUCURSALES}\n{id_comercio}|1|{i}|Mock {i}|Supermercado|Calle Falsa|{100 + i}|"
                  f"{lat:.6f}|{lon:.6f}|||7600|Mar del Plata|AR-B\n")
    filas = [ENC_PRODUCTOS]
    for ean, desc, marca, base in catalogo:
        if rng.random() < cfg.faltantes:
            continue
        precio = round(base * factor_cadena * rng.uniform(0.85, 1.15), 2)
        promo = f"{precio * 0.8:.2f}|Producto en Oferta" if rng.random() < 0.05 else "|"
        filas.append(f"{id_comercio}|1|{i}|{ean}|1|{desc}|1|UNI|{marca}|{precio:.2f}|||UNI|{promo}||")
    filas.append(f"\nÚltima actualización: {cfg.fecha}T05:00:00-03:00\n")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("comercio.csv", "\ufeff" + comercio)
        z.writestr("sucursales.csv", "\ufeff" + sucursales)
        z.writestr("productos.csv", "\ufeff" + "\n".join(filas))
    return buf.getvalue()


def crear_app(cfg: ConfigMock) -> web.Application:
    catalogo = cargar_catalogo(cfg)
    rng_red = random.Random(cfg.semilla)   # latencia y errores

    @lru_cache(maxsize=None)
    def zip_de(i: int) -> bytes:
        # Se genera una sola vez por sucursal: lo que se mide es la espera de red, no la generación.
        return generar_zip(cfg, catalogo, i)

    if cfg.precalentar:
        for i in range(cfg.n):
            zip_de(i)

    async def indice(_: web.Request) -> web.Response:
        return web.json_response({"fecha": cfg.fecha, "endpoints": [f"/sucursal/{i}.zip" for i in range(cfg.n)]})

    async def sucursal(request: web.Request) -> web.Response:
        i = int(request.match_info["i"])
        if not 0 <= i < cfg.n:
            raise web.HTTPNotFound()
        demora = cfg.latencia_ms + rng_red.uniform(-cfg.jitter_ms, cfg.jitter_ms)
        await asyncio.sleep(max(demora, 0) / 1000)
        if rng_red.random() < cfg.tasa_error:
            raise web.HTTPServiceUnavailable(text="error simulado")
        return web.Response(body=zip_de(i), content_type="application/zip")

    async def salud(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    app = web.Application()
    app.router.add_get("/indice", indice)
    app.router.add_get(r"/sucursal/{i:\d+}.zip", sucursal)
    app.router.add_get("/salud", salud)
    app[CONFIG] = cfg
    app[CATALOGO] = catalogo
    return app
