import pytest

from canasta import consultas
from canasta.db.conexion import conectar
from canasta.models import Fuente
from canasta.pipeline import secuencial


@pytest.fixture
def con(sepa_zip, tmp_path):
    db = tmp_path / "t.db"
    secuencial.ejecutar(Fuente.archivo(sepa_zip), db, zona=None)
    c = conectar(db)
    yield c
    c.close()


def test_buscar_compara_entre_sucursales(con):
    [r] = consultas.buscar(con, "fideos lucchetti")
    assert (r.minimo, r.maximo) == (1905.0, 2000.0)
    assert r.presentacion == "500 g"
    assert r.por_unidad == pytest.approx(3810.0)     # $ por kg


def test_buscar_usa_promo_y_es_insensible_a_mayusculas_y_tildes(con):
    [r] = consultas.buscar(con, "léche")
    assert r.minimo == 1200.0


def test_buscar_todas_las_palabras(con):
    assert consultas.buscar(con, "fideos leche") == []


def test_buscar_por_marca(con):
    assert len(consultas.buscar(con, "serenisima")) == 1


def test_buscar_filtrando_cadena(con):
    assert consultas.buscar(con, "fideos", cadena="vea")
    assert consultas.buscar(con, "fideos", cadena="coto") == []


def test_resumen(con):
    r = consultas.resumen(con)
    assert r["fechas"] == ["2026-10-28"]
    assert (r["sucursales"], r["productos"], r["precios"]) == (2, 3, 4)


def test_sucursales_con_precios(con):
    """Las dos sucursales del ZIP tienen precios (sin zona entra también Miramar), con sus coordenadas."""
    s = consultas.sucursales_con_precios(con)
    assert [(c.id, c.lat, c.lon) for c in s] == [("9-1-1", -38.0016, -57.5502), ("9-1-2", -38.2422, -57.7948)]


# --- Con historial (RF-6.3) cuenta solo el último precio de cada sucursal ---------------------

def _precio_viejo(con):
    """Vea vendía la leche Serenísima más barata hace un mes (1000); hoy la vende a 1500."""
    from canasta.models import FilaNormalizada
    from canasta.pipeline.escritor import Escritor
    e = Escritor(con)
    e.guardar_lote([FilaNormalizada("9-1-1", "7790000000011", "7790000000011", "LECHE ENTERA SERENISIMA 1 L", "",
                                    1.0, "l", 1000, None, "2026-10-01")])
    e.confirmar()


def test_buscar_usa_el_ultimo_precio_de_cada_sucursal(base):
    _precio_viejo(base)
    [r] = [x for x in consultas.buscar(base, "leche serenisima") if x.descripcion == "LECHE ENTERA SERENISIMA 1 L"]
    assert (r.minimo, r.maximo) == (1300, 1600)                 # la promo de Carrefour, no el precio viejo de Vea
    assert {d.cadena: d.precio for d in r.detalle}["Vea"] == 1500
