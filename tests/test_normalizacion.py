import pytest

from canasta.models import FilaPrecio
from canasta.pipeline.normalizacion import normalizar_fila, unidad_base


def fila(desc="X", cant="1", unidad="UNI", precio="100", promo="", pid="7790000000001", es_ean=True):
    return FilaPrecio("9-1-1", "9", pid, es_ean, desc, "", cant, unidad, precio, promo, "2026-10-28")


@pytest.mark.parametrize("texto, esperado", [
    ("KG", ("kg", 1.0)), ("Kg ", ("kg", 1.0)), ("kgm", ("kg", 1.0)), ("kgr", ("kg", 1.0)),
    ("GRM", ("kg", 0.001)), ("gr.", ("kg", 0.001)),
    ("lt", ("l", 1.0)), ("ltr", ("l", 1.0)), ("CM3", ("l", 0.001)), ("cmq", ("l", 0.001)), ("CC", ("l", 0.001)),
    ("UNI", ("un", 1.0)), ("EA", ("un", 1.0)), ("uni.", ("un", 1.0)), ("unidad", ("un", 1.0)),
    ("Precio x 100 Gr", ("kg", 0.001)), ("Precio x 1 Kg", ("kg", 1.0)), ("Precio x 1000 cc", ("l", 0.001)),
    ("raro", None),
])
def test_unidad_base(texto, esperado):
    assert unidad_base(texto) == esperado


@pytest.mark.parametrize("desc, cant, unidad, esperado", [
    ("FIDEOS X 500 GRS", "1", "UNI", (0.5, "kg")),
    ("GASEOSA 2,25 LTS", "1", "UNI", (2.25, "l")),
    ("SHAMPOO X400CC", "1", "UNI", (0.4, "l")),
    ("CANASTA INOD", "27", "GR", (0.027, "kg")),     # campos numéricos mandan
    ("PEPINO", "1", "KGM", (1.0, "kg")),
    ("CEPILLO PARA ROPA", "1", "UN", (1.0, "un")),
    ("PACK", "6", "UNI", (6.0, "un")),
    # Cencosud: campos numéricos mal informados, el tamaño real está en la descripción
    ("Leche Entera 3% Casanto 1L SCH-1000-ml.", "1.00", "ml.", (1.0, "l")),
    ("Yerba mate ROMANCE c/ palo suave PAQ-1000-gr.", "1.00", "gr.", (1.0, "kg")),
])
def test_presentacion(desc, cant, unidad, esperado):
    r = normalizar_fila(fila(desc, cant, unidad))
    assert (pytest.approx(r.cantidad), r.unidad) == esperado


def test_precio_por_unidad_usa_promo():
    r = normalizar_fila(fila("LECHE 1 L", precio="1500", promo="1200"))
    assert r.precio_por_unidad == 1200


def test_promo_mayor_a_lista_se_ignora():
    assert normalizar_fila(fila(precio="100", promo="150")).precio_promo is None


def test_precio_invalido():
    assert normalizar_fila(fila(precio="")) == "precio_invalido"
    assert normalizar_fila(fila(precio="0")) == "precio_invalido"


def test_codigo_interno_no_es_ean():
    r = normalizar_fila(fila(pid="0000000000356", es_ean=False))
    assert r.ean is None and r.codigo == "9:0000000000356"
