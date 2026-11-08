"""API FastAPI y página mínima (RF-9.2, RF-9.3).

    GET  /           página: formulario con la lista y, si se mandó, el resultado
    GET  /resumen    qué hay cargado en la base
    GET  /buscar     productos y precios por cadena
    POST /optimizar  la mejor forma de comprar una lista (JSON)

Como la CLI, solo valida la entrada, llama a las mismas funciones de servicio (`consultas` y
`optimizar_lista`) y da formato a la salida (RNF-1.6). La página se arma en el servidor, sin
JavaScript, y todo texto que viene de la lista o de la base se escapa antes de mostrarlo.
"""
import html
import sqlite3
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from canasta import consultas
from canasta.config import ATRIBUCION, AVISO_PRECIOS, COSTO_FIJO, DB_PATH, K_COMERCIOS, K_MAXIMO, M_CANDIDATAS
from canasta.db.conexion import conectar
from canasta.formato import direccion, nombre_sucursal, pesos
from canasta.models import OpcionCompra, ResultadoOptimizacion
from canasta.optimizador.servicio import optimizar_lista

_LARGO_MAXIMO_LISTA = 10_000   # caracteres: unos 300 renglones


class PedidoOptimizacion(BaseModel):
    """Cuerpo de POST /optimizar. Los límites son los mismos que valida la CLI."""
    lista: str = Field(min_length=1, max_length=_LARGO_MAXIMO_LISTA,
                       description='Un producto por renglón, con cantidad opcional: "2 x leche entera 1 l"')
    k: int = Field(K_COMERCIOS, ge=1, le=K_MAXIMO, description="Máximo de sucursales a combinar")
    m: int = Field(M_CANDIDATAS, ge=1, description="Sucursales candidatas (las más baratas del modo A)")
    costo_fijo: float = Field(COSTO_FIJO, ge=0, description="$ por cada sucursal adicional")
    penalizacion: float | None = Field(None, ge=0, description="$ por unidad faltante (por defecto, el precio más caro)")


def _opcion_json(o: OpcionCompra, sucursales: dict) -> dict:
    return {
        "sucursales": [{"id": s, "nombre": nombre_sucursal(sucursales[s]), "direccion": direccion(sucursales[s])}
                       for s in o.sucursales],
        "total": round(o.total, 2),
        "faltantes": o.faltantes,
        "detalle": [{
            "item": c.item.item.texto, "cantidad": c.item.item.cantidad, "producto": c.item.descripcion,
            "sucursal": c.sucursal, "precio": c.precio,
            "precio_por_unidad": None if c.precio_por_unidad is None else round(c.precio_por_unidad, 2),
            "subtotal": round(c.subtotal, 2),
        } for c in o.detalle],
    }


def resultado_json(r: ResultadoOptimizacion) -> dict:
    """El resultado del optimizador como JSON, con la atribución de la fuente (RF-9.3)."""
    sucursales = {s.id: s for s in r.sucursales}
    return {
        "mejor": _opcion_json(r.mejor, sucursales),
        "mejor_unica": _opcion_json(r.mejor_unica, sucursales),
        "promedio": round(r.promedio, 2),
        "mas_cara": round(r.mas_cara, 2),
        "ahorro": {"vs_unica": round(r.ahorro_vs_unica, 2), "vs_promedio": round(r.ahorro_vs_promedio, 2),
                   "vs_mas_cara": round(r.ahorro_vs_mas_cara, 2)},
        "no_encontrados": [i.texto for i in r.no_encontrados],
        "fuente": ATRIBUCION,
        "aviso": AVISO_PRECIOS,
    }


def crear_app(db_path: Path = DB_PATH) -> FastAPI:
    """Arma la aplicación sobre la base `db_path` (los tests usan una base propia)."""
    app = FastAPI(title="Canasta Inteligente",
                  description=f"Dónde conviene comprar una lista de compras. {ATRIBUCION}. {AVISO_PRECIOS}")

    def abrir() -> sqlite3.Connection:
        if not db_path.exists():
            raise HTTPException(503, f"No existe la base {db_path}; corré primero: python -m canasta ingesta")
        return conectar(db_path)

    @app.get("/resumen")
    def resumen() -> dict:
        con = abrir()
        try:
            r = consultas.resumen(con)
        finally:
            con.close()
        return {
            "fechas": r["fechas"], "sucursales": r["sucursales"], "productos": r["productos"],
            "precios": r["precios"],
            "vinculados": {"productos": r["vinculados"][0], "grupos": r["vinculados"][1]},
            "por_cadena": [{"cadena": c, "sucursales": s, "productos": p, "precios": n}
                           for c, s, p, n in r["por_cadena"]],
        }

    @app.get("/buscar")
    def buscar(texto: str = Query(min_length=1, description="palabras a buscar, ej.: leche entera"),
               limite: int = Query(10, ge=1, le=100), cadena: str | None = None) -> list[dict]:
        con = abrir()
        try:
            resultados = consultas.buscar(con, texto, limite, cadena)
        finally:
            con.close()
        return [{
            "producto_id": r.producto_id, "descripcion": r.descripcion, "marca": r.marca,
            "presentacion": r.presentacion, "minimo": r.minimo, "maximo": r.maximo, "cadenas": r.cadenas,
            "por_unidad": None if r.por_unidad is None else round(r.por_unidad, 2),
            "detalle": [{"cadena": d.cadena, "sucursal": d.sucursal, "precio": d.precio} for d in r.detalle],
        } for r in resultados]

    @app.post("/optimizar")
    def optimizar(pedido: PedidoOptimizacion) -> dict:
        con = abrir()
        try:
            r = optimizar_lista(con, pedido.lista, k=pedido.k, m=pedido.m, costo_fijo=pedido.costo_fijo,
                                penalizacion=pedido.penalizacion)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        finally:
            con.close()
        return resultado_json(r)

    @app.get("/", response_class=HTMLResponse)
    def pagina(lista: str = Query("", max_length=_LARGO_MAXIMO_LISTA), k: int = Query(K_COMERCIOS, ge=1, le=K_MAXIMO),
               costo_fijo: float = Query(COSTO_FIJO, ge=0)) -> str:
        cuerpo = ""
        if lista.strip():
            con = abrir()
            try:
                cuerpo = _html_resultado(optimizar_lista(con, lista, k=k, costo_fijo=costo_fijo))
            except ValueError as e:
                cuerpo = f'<p class="error">{html.escape(str(e))}</p>'
            finally:
                con.close()
        return _html_pagina(lista, k, costo_fijo, cuerpo)

    return app


_ESTILO = """
:root { --texto: #1d2329; --suave: #5b6670; --borde: #d8dde2; --fondo: #f6f7f9; --acento: #1f6f4a; }
body { font-family: system-ui, sans-serif; color: var(--texto); background: var(--fondo); margin: 0; }
main { max-width: 960px; margin: 0 auto; padding: 24px 16px 48px; }
h1 { margin: 0 0 4px; } .bajada { color: var(--suave); margin: 0 0 20px; }
form { background: #fff; border: 1px solid var(--borde); border-radius: 8px; padding: 16px; }
textarea { width: 100%; box-sizing: border-box; min-height: 160px; font: inherit; padding: 8px; }
.opciones { display: flex; gap: 16px; flex-wrap: wrap; align-items: end; margin-top: 12px; }
label { display: flex; flex-direction: column; gap: 4px; font-size: 14px; color: var(--suave); }
button { background: var(--acento); color: #fff; border: 0; border-radius: 6px; padding: 10px 18px; font: inherit; cursor: pointer; }
section { background: #fff; border: 1px solid var(--borde); border-radius: 8px; padding: 16px; margin-top: 20px; }
.total { font-size: 22px; font-weight: 600; margin: 0 0 8px; }
.tabla { overflow-x: auto; } table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--borde); }
td.num, th.num { text-align: right; white-space: nowrap; }
.falta { color: #a33; } .error { color: #a33; font-weight: 600; }
footer { color: var(--suave); font-size: 13px; margin-top: 24px; }
"""


def _html_pagina(lista: str, k: int, costo_fijo: float, cuerpo: str) -> str:
    opciones_k = "".join(f'<option value="{n}"{" selected" if n == k else ""}>{n}</option>'
                         for n in range(1, K_MAXIMO + 1))
    ejemplo = "2 x leche entera 1 l&#10;yerba 1 kg&#10;tomate perita 1 kg&#10;papa"
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Canasta Inteligente</title><style>{_ESTILO}</style></head>
<body><main>
<h1>Canasta Inteligente</h1>
<p class="bajada">Escribí tu lista y te decimos en qué supermercado de Mar del Plata y Batán conviene comprarla.</p>
<form method="get" action="/">
  <label for="lista">Lista de compras (un producto por renglón; cantidad opcional: «2 x leche entera 1 l»)</label>
  <textarea id="lista" name="lista" placeholder="{ejemplo}">{html.escape(lista)}</textarea>
  <div class="opciones">
    <label>Hasta cuántas sucursales<select name="k">{opciones_k}</select></label>
    <label>Costo por sucursal adicional ($)<input type="number" name="costo_fijo" min="0" step="100" value="{costo_fijo:g}"></label>
    <button type="submit">Calcular</button>
  </div>
</form>
{cuerpo}
<footer>{html.escape(ATRIBUCION)}. {html.escape(AVISO_PRECIOS)} · <a href="/docs">API</a></footer>
</main></body></html>"""


def _html_resultado(r: ResultadoOptimizacion) -> str:
    sucursales = {s.id: s for s in r.sucursales}
    mejor = r.mejor
    numero = {s: i for i, s in enumerate(mejor.sucursales, 1)}
    e = html.escape
    lista_sucursales = "".join(
        f"<li>[{numero[s]}] {e(nombre_sucursal(sucursales[s]))}"
        + (f" — {e(direccion(sucursales[s]))}" if direccion(sucursales[s]) else "") + "</li>"
        for s in mejor.sucursales)
    filas = []
    for c in mejor.detalle:
        item = f"{c.item.item.cantidad} x {c.item.item.texto}"
        if c.sucursal is None:
            filas.append(f'<tr><td>{e(item)}</td><td>{e(c.item.descripcion)}</td>'
                         f'<td class="falta" colspan="3">no se consigue (penalización)</td>'
                         f'<td class="num">{pesos(c.subtotal)}</td></tr>')
            continue
        por_unidad = pesos(c.precio_por_unidad) if c.precio_por_unidad else "-"
        filas.append(f"<tr><td>{e(item)}</td><td>{e(c.item.descripcion)}</td><td>[{numero[c.sucursal]}]</td>"
                     f'<td class="num">{pesos(c.precio)}</td><td class="num">{por_unidad}</td>'
                     f'<td class="num">{pesos(c.subtotal)}</td></tr>')
    no_encontrados = ""
    if r.no_encontrados:
        no_encontrados = ("<p>No encontrados: " + e(", ".join(i.texto for i in r.no_encontrados))
                          + ". Probá con otras palabras.</p>")
    unica, cara = r.mejor_unica, r.ranking[-1]
    n = len(mejor.sucursales)
    return f"""<section>
<p class="total">Mejor opción: {pesos(mejor.total)} en {n} sucursal{"es" if n > 1 else ""}</p>
<ul>{lista_sucursales}</ul>
<div class="tabla"><table>
<thead><tr><th>Ítem</th><th>Producto elegido</th><th>Sucursal</th><th class="num">Precio</th>
<th class="num">$/kg·l·un</th><th class="num">Subtotal</th></tr></thead>
<tbody>{"".join(filas)}</tbody></table></div>
{no_encontrados}
</section>
<section>
<p><strong>Ahorro</strong></p>
<ul>
<li>{pesos(r.ahorro_vs_unica)} frente a la mejor sucursal única ({e(nombre_sucursal(sucursales[unica.sucursales[0]]))}, {pesos(unica.total)})</li>
<li>{pesos(r.ahorro_vs_promedio)} frente al promedio de {len(r.ranking)} sucursales ({pesos(r.promedio)})</li>
<li>{pesos(r.ahorro_vs_mas_cara)} frente a la más cara ({e(nombre_sucursal(sucursales[cara.sucursales[0]]))}, {pesos(cara.total)})</li>
</ul>
<p>{e(ATRIBUCION)}. {e(AVISO_PRECIOS)}</p>
</section>"""


app = crear_app()
