import pytest

from canasta.models import FilaPrecio
from canasta.pipeline.normalizacion import normalizar_fila, unidad_base


def fila(desc="X", cant="1", unidad="UNI", precio="100", promo="", pid="7790000000001", es_ean=True,
         ref=("", "", "")):
    return FilaPrecio("9-1-1", "9", pid, es_ean, desc, "", cant, unidad, precio, promo, "2026-10-28", *ref)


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
    # Pack sin otra fuente que lo confirme: se toma el tamaño de una unidad
    ("DONUTS LECHE BR BONAFIDE 24 X 78 GRS", "1", "UNI", (0.078, "kg")),
    # Medidas, no packs: el "X" entre dos números sin unidad de peso o volumen no multiplica
    ("PAÑO DE PISO GRIS 50X60", "1", "UNI", (1.0, "un")),
    ("BOLSA HERMTIC MED 18X20CM", "50", "UNI", (50.0, "un")),
    # Cantidad de unidades escrita solo en la descripción
    ("BOLSA DE RESIDUOS VIRULANA 50X70 CM X 30 UNI", "1", "UNI", (30.0, "un")),
    ("SEPARADORES P/FREEZER GLOW PAQ 100 UNI", "", "", (100.0, "un")),
    ("ROLLO COCINA CAMPANITA CLASSIC  PAQ 3 UNI 12.3 MT2", "", "", (3.0, "un")),
    # Número que es parte del nombre: sin confirmación no se multiplica
    ("VERMUT ROJO 746 X 750 CC", "1", "UNI", (0.75, "l")),
    ("ENJUAGUE BUCAL ENCIAS SALUD COLGATE TOTAL12 X500CC", "1", "UNI", (0.5, "l")),
    ("BOLSA RES 60X90 ROLL", "10", "UN", (10.0, "un")),
    # Si los campos dan peso o volumen, una cantidad de unidades en el texto no lo reemplaza
    ("CALDO P PCIO CARNE 6UNI", "57", "GR", (0.057, "kg")),
    ("SORRENTINOS MUZZARELLA/TOMATE/  VERDEDO BJA 1 UNI", "320", "GR", (0.32, "kg")),
    # Variantes de Cencosud que no se reconocían
    ("Aderezo SUEÑO VERDE - Coleslaw BOT-200-mi", "", "", (0.2, "l")),
    ("Fajina de encendido HUMOS PAQ-3-dm3", "", "", (3.0, "l")),
])
def test_presentacion(desc, cant, unidad, esperado):
    r = normalizar_fila(fila(desc, cant, unidad))
    assert (pytest.approx(r.cantidad), r.unidad) == esperado


# Packs (RF-4.3): el total se usa solo si lo confirman los campos o el precio de referencia de la
# cadena (precio de lista / precio de referencia = cantidad, con 10 % de tolerancia). Casos reales.
@pytest.mark.parametrize("desc, cant, unidad, precio, ref, esperado", [
    # los campos ya traen el total
    ("INFUSION LIMON 20X2GR", "40", "GR", "5059", ("12647.50", "100.00", "GR"), (0.04, "kg")),
    # Carrefour: "1 UNI" en los campos; la referencia es $/kg y la cantidad del envase
    ("ALFAJOR CHOCOLATE NEGRO CARREFOUR 6 X 50 GRS", "1", "UNI", "5650", ("18833.33", "300", "GRM"), (0.3, "kg")),
    ("GASEOSA PACK 6 X 1.5 L", "1", "UNI", "9000", ("1000", "9", "LTR"), (9.0, "l")),
    ("MAQUINA DESECHABLE COMFORT 2 BIC 5X4 UNI", "1", "UNI", "8000", ("400", "1", "UNI"), (20.0, "un")),
    # la referencia desmiente el pack: el número es parte del nombre o del modelo
    ("ESPUMANTE EXTRA BRUT LATITUD 33 X 750 CC", "1", "UNI", "10669", ("14225.33", "750", "CM3"), (0.75, "l")),
    ("ACEITE GNC SUPER 20W 50 X 4LT", "1", "UNI", "65442", ("16360.50", "4", "LTR"), (4.0, "l")),
    ("CREMA DENTAL ORIG MINT COLGATE TOTAL 12 X 90 GRM", "1", "UNI", "7199", ("79988.89", "90", "GRM"), (0.09, "kg")),
    ("ALIMENTO PERROS PEDIGREE ADULTO PESOP IDEAL 6X3 KG", "1", "UNI", "12809", ("4269.67", "3000", "GRM"), (3.0, "kg")),
    # Cencosud: la referencia sale de sus campos mal cargados; manda la descripción
    ("Leche Descremada 1% Casanto 1L SCH-1000-ml.", "1.00", "ml.", "1785", ("178500.00", "100", "ml."), (1.0, "l")),
])
def test_pack_confirmado(desc, cant, unidad, precio, ref, esperado):
    r = normalizar_fila(fila(desc, cant, unidad, precio=precio, ref=ref))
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
