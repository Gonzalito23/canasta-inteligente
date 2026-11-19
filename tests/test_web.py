"""T21 y T23: API y página web (RF-9.2, RF-9.3). Usan la base chica de conftest.py: los totales
esperados están calculados a mano en test_optimizador.py."""
import pytest
from fastapi.testclient import TestClient

from canasta.config import ATRIBUCION, CENTRO
from canasta.models import Cercania
from canasta.optimizador.servicio import optimizar_lista
from canasta.web.app import crear_app, resultado_json

LISTA = "2 x leche entera 1 l\nazucar\ntomate perita\nunicornio\n"


@pytest.fixture
def cliente(base, tmp_path):
    return TestClient(crear_app(tmp_path / "c.db"))


def test_resumen(cliente):
    r = cliente.get("/resumen").json()
    assert r["sucursales"] == 3 and r["vinculados"] == {"productos": 2, "grupos": 1}
    assert {c["cadena"] for c in r["por_cadena"]} == {"Vea", "Carrefour", "Coto"}


def test_buscar(cliente):
    r = cliente.get("/buscar", params={"texto": "leche entera"}).json()
    assert r[0]["descripcion"] == "LECHE ENTERA SERENISIMA 1 L" and r[0]["cadenas"] == 3
    assert r[0]["minimo"] == 1300          # la promo de Carrefour


def test_optimizar_da_lo_mismo_que_el_servicio(cliente, base):
    """La API y la CLI llaman a la misma función: mismo resultado para la misma lista (RNF-1.6)."""
    r = cliente.post("/optimizar", json={"lista": LISTA, "k": 2}).json()
    esperado = optimizar_lista(base, LISTA, k=2)
    assert r["mejor"]["total"] == pytest.approx(esperado.mejor.total) == pytest.approx(5600)
    assert [s["id"] for s in r["mejor"]["sucursales"]] == ["10-1-1", "12-1-1"]
    assert r["mejor_unica"]["total"] == pytest.approx(5800)
    assert r["ahorro"] == {"vs_unica": 200.0, "vs_promedio": 466.67, "vs_mas_cara": 600.0}
    assert r["no_encontrados"] == ["unicornio"]
    assert r["fuente"] == ATRIBUCION and "precios informados por las cadenas" in r["aviso"]
    tomate = r["mejor"]["detalle"][2]
    assert (tomate["sucursal"], tomate["precio"], tomate["precio_por_unidad"]) == ("12-1-1", 1800, 1800)


@pytest.mark.parametrize("cuerpo, codigo", [
    ({"lista": LISTA, "k": 4}, 422),      # k va de 1 a 3, como en la CLI
    ({"lista": "", "k": 2}, 422),
    ({"lista": "unicornio", "k": 2}, 400),
])
def test_optimizar_valida(cliente, cuerpo, codigo):
    respuesta = cliente.post("/optimizar", json=cuerpo)
    assert respuesta.status_code == codigo
    if codigo == 400:
        assert "ningún ítem" in respuesta.json()["detail"]


def test_pagina_sin_lista_muestra_el_formulario(cliente):
    texto = cliente.get("/formulario").text
    assert '<form method="get" action="/formulario">' in texto and "<textarea" in texto
    assert ATRIBUCION in texto and "precios informados por las cadenas" in texto


def test_pagina_con_lista_muestra_el_resultado(cliente):
    texto = cliente.get("/formulario", params={"lista": LISTA, "k": 2}).text
    assert "Mejor opción: $5.600,00 en 2 sucursales" in texto
    assert "Carrefour Constitución" in texto and "Coto Juan B. Justo" in texto
    assert "$200,00 frente a la mejor sucursal única" in texto
    assert "No encontrados: unicornio" in texto
    assert ATRIBUCION in texto


def test_pagina_escapa_lo_que_escribe_el_usuario(cliente):
    texto = cliente.get("/formulario", params={"lista": "<script>alert(1)</script>"}).text
    assert "<script>alert(1)</script>" not in texto
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in texto


def test_pagina_nada_encontrado(cliente):
    texto = cliente.get("/formulario", params={"lista": "unicornio"}).text
    assert 'class="error"' in texto and "ningún ítem" in texto


def test_sin_base_explica_que_hacer(tmp_path):
    respuesta = TestClient(crear_app(tmp_path / "no_existe.db")).get("/resumen")
    assert respuesta.status_code == 503 and "python -m canasta ingesta" in respuesta.json()["detail"]


def test_sugerencias(cliente):
    r = cliente.get("/sugerencias", params={"q": "leche cas"}).json()
    assert r == [{"codigo": "7790000000028", "descripcion": "LECHE ENTERA CASANTO 1 L", "presentacion": "1 l",
                  "cadenas": 1, "desde": 1100.0}]
    assert cliente.get("/sugerencias", params={"q": "l"}).status_code == 422     # al menos dos letras


def test_optimizar_por_productos(cliente):
    cuerpo = {"productos": [{"codigo": "7790000000011", "cantidad": 2}, {"codigo": "7790000000059", "cantidad": 1},
                            {"codigo": "9:0000000000373", "cantidad": 1}], "k": 2}
    r = cliente.post("/optimizar", json=cuerpo).json()
    assert r["mejor"]["total"] == pytest.approx(5600)
    assert cliente.post("/optimizar", json={"k": 2}).status_code == 422          # ni lista ni productos


# --- El mapa: sucursales y cálculo solo con las más cercanas -----------------------------------

CERCA = {"cerca": {"lat": -38.0, "lon": -57.55}, "cercanas": 2}     # Vea ~0,2 km, Carrefour ~5,7 km


def test_sucursales(cliente):
    r = cliente.get("/sucursales").json()
    assert r["centro"] == list(CENTRO)
    assert [(s["id"], s["nombre"], s["lat"], s["lon"]) for s in r["sucursales"]] == [
        ("10-1-1", "Carrefour Constitución", -37.9539, -57.5792),
        ("12-1-1", "Coto Juan B. Justo", -38.0794, -57.5833),
        ("9-1-1", "Vea Centro", -38.0016, -57.5502)]


def test_optimizar_con_cercanas_da_lo_mismo_que_el_servicio(cliente, base):
    r = cliente.post("/optimizar", json={"lista": LISTA, "k": 2, **CERCA}).json()
    assert r == resultado_json(optimizar_lista(base, LISTA, k=2, cercania=Cercania(-38.0, -57.55, 2)))
    assert [(c["id"], c["nombre"]) for c in r["cercanas"]] == [("9-1-1", "Vea Centro"),
                                                               ("10-1-1", "Carrefour Constitución")]
    assert r["cercanas"][1]["distancia_km"] == 5.73
    assert [s["id"] for s in r["mejor"]["sucursales"]] == ["10-1-1"]


def test_optimizar_sin_cercania_no_trae_cercanas(cliente):
    assert cliente.post("/optimizar", json={"lista": LISTA, "k": 2}).json()["cercanas"] == []


@pytest.mark.parametrize("cuerpo", [
    {"lista": LISTA, "cerca": {"lat": -38.0, "lon": -57.55}},       # falta cuántas
    {"lista": LISTA, "cercanas": 2},                                # falta dónde
    {"lista": LISTA, **CERCA, "cercanas": 0},
    {"lista": LISTA, "cerca": {"lat": 200, "lon": -57.55}, "cercanas": 2},
])
def test_optimizar_valida_la_cercania(cliente, cuerpo):
    assert cliente.post("/optimizar", json=cuerpo).status_code == 422


def test_optimizar_cercanas_que_no_venden_la_lista(cliente):
    cuerpo = {"lista": "leche entera casanto", "cerca": {"lat": -38.0794, "lon": -57.5833}, "cercanas": 1}
    respuesta = cliente.post("/optimizar", json=cuerpo)
    assert respuesta.status_code == 400 and "más cercana" in respuesta.json()["detail"]


def test_optimizar_sin_sucursales_a_menos_de_20_km(cliente):
    """La página necesita distinguir este caso para pedir la ubicación a mano: viene con un código."""
    cuerpo = {"lista": LISTA, "cerca": {"lat": -34.61, "lon": -58.43}, "cercanas": 5}
    respuesta = cliente.post("/optimizar", json=cuerpo)
    assert respuesta.status_code == 400
    assert respuesta.json()["detail"] == {"codigo": "sin_sucursales_cerca",
                                          "mensaje": "No hay sucursales a menos de 20 km de tu ubicación."}


def test_pagina_principal(cliente):
    """GET / sirve la página con la herramienta (canasta/web/static/index.html), la fuente y su kit."""
    texto = cliente.get("/").text
    assert 'id="buscar"' in texto and "Armar mi lista" in texto and ATRIBUCION in texto
    assert cliente.get("/app.js").status_code == 200
    assert cliente.get("/assets/system.css").status_code == 200
    # el mapa: su módulo y Leaflet, guardado en el proyecto (no se baja de internet)
    assert "data-cerca" in texto and "assets/vendor/leaflet/leaflet.js" in texto
    for archivo in ("/cerca.js", "/assets/vendor/leaflet/leaflet.js", "/assets/vendor/leaflet/leaflet.css",
                    "/assets/vendor/leaflet/LICENSE"):
        assert cliente.get(archivo).status_code == 200, archivo


@pytest.mark.parametrize("ruta", ["/", "/app.css", "/assets/logo/logo.png"])
def test_la_pagina_se_revalida_siempre(cliente, ruta):
    # Sin Cache-Control, el navegador reusa su copia vieja (un logo o un estilo ya cambiado) sin preguntar.
    respuesta = cliente.get(ruta)
    assert respuesta.status_code == 200 and respuesta.headers.get("cache-control") == "no-cache"
