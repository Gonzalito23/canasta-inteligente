"""T13: matching de productos entre cadenas, por EAN y por similitud de texto (RF-5.1 a RF-5.3)."""
import csv
import io
import zipfile

import pytest

from canasta import cli
from canasta.consultas import huella
from canasta.db.conexion import conectar
from canasta.models import Fuente, ProductoMatching, Vinculo
from canasta.pipeline import coordinador, secuencial
from canasta.pipeline.matching import (
    agrupar, crear_tareas, marcas_compatibles, normalizar_texto, preparar, vincular_lote,
)
from canasta.pipeline.trabajo import verificar_conteo
from canasta.zona import Zona


def prod(codigo, desc, marca="", cantidad=1.0, unidad="kg", empresas=("10",), ean=None):
    return preparar(ProductoMatching(codigo, ean, desc, marca, cantidad, unidad, frozenset(empresas)))


def vincular(*productos, umbral=90):
    """Corre el matching completo en memoria: chunks, comparación y grupos."""
    vinculos = [v for lote, candidatos in crear_tareas(list(productos), tam_chunk=2)
                for v in vincular_lote(lote, candidatos, umbral)]
    return agrupar(list(productos), vinculos)


@pytest.mark.parametrize("descripcion, esperado", [
    ("queso por salut TREGAR PAQ-1-Kg", "queso por salut tregar"),
    ("QUESO CHEDDAR LA SUERTE X KGM", "queso cheddar suerte"),
    ("TOMATE PERITA X KG.", "tomate perita"),
    ("CAFE MOLIDO COTO PAQ 500 GRM", "cafe molido coto"),
    ("ENTRAÑA DE NOVILLITO", "entrana novillito"),
])
def test_normalizar_texto(descripcion, esperado):
    assert normalizar_texto(descripcion) == esperado


@pytest.mark.parametrize("a, b, esperado", [
    ("LA SERENISIMA", "LA SERENÍSIMA", True),
    ("S/D", "TREGAR", True),                     # marca genérica: no decide
    ("", "CAGNOLI", True),
    ("CARREFOUR ETIQUETA N", "CARREFOUR", True),  # una contiene a la otra (nombre recortado)
    ("TREGAR", "LA PAULINA", False),
])
def test_marcas_compatibles(a, b, esperado):
    assert marcas_compatibles(preparar_marca(a), preparar_marca(b)) is esperado


def preparar_marca(m):
    return prod("x", "x", marca=m).marca


# Casos reales de Mar del Plata (descripciones tal como las informan las cadenas).
@pytest.mark.parametrize("a, b", [
    (("queso cheddar LA SUERTE PAQ-1-Kg", "LA SUERTE"), ("QUESO CHEDDAR LA SUERTE X KGM", "LA SUERTE")),
    (("TOMATE PERITA X KG.", "S/D"), ("TOMATE PERITA", "SIN MARCA")),
    (("Longaniza cagnoli  calabresa PZA-1-Kg", "CAGNOLI"), ("LONGANIZA CAGNOLI CALABRESA X KG", "CAGNOLI")),
    (("QUESO CREMOSO HORMA LA PAULINA X KG", "LA PAULINA"), ("QUESO CREMOSO LA PAULINA HORMA X KG", "LA PAULINA")),
    # Carrefour informa la marca con un carácter roto: se parece lo suficiente
    (("QUESO PORT SALUT LA SEREN SIMA SIN LACTOSA X KG", "LA SERENISIMA"),
     ("QUESO PORT SALUT SIN LACTOSA LA SERENISIMA X KG", "LA SERENISIMA")),
    # T22: la marca propia de una cadena que no figura en la descripción es la etiqueta de la
    # carnicería o la panadería, no la de un fabricante: no separa el mismo corte
    (("BIFE DE CHORIZO NOVILLITO X KG", "CARREFOUR EL MERCADO"), ("BIFE DE CHORIZO NOVILLITO  X KG", "COTO")),
    (("PAN FRANCES", "IGEA"), ("PAN FRANCES X KG (ELAB.P.)", "CARREFOUR CRISTAL")),
    # T22: "SL" es "sin lactosa"; "trozado" es cómo se corta la pieza, no otro producto
    (("QUESO PATEGRÁS SIN LACTOSA LA SERENISIMA X KGM", "LA SERENISIMA"),
     ("Queso Pategras La Serenisima SL PAQ-1-Kg", "LA SERENISIMA")),
    (("BONDIOLA LARIO X KG TROZADO", "S/D"), ("Bondiola LARIO SOB-1-Kg", "LARIO")),
])
def test_matching_vincula_el_mismo_producto(a, b):
    grupos = vincular(prod("9:1", *a, empresas=("9",)), prod("12:1", *b, empresas=("12",)))
    assert {e.codigo: e.grupo for e in grupos} == {"12:1": "12:1", "9:1": "12:1"}


@pytest.mark.parametrize("a, b", [
    (("BIFE ANCHO NOVILLITO X KG", ""), ("BIFE ANGOSTO DE NOVILLITO", "SIN MARCA")),
    (("TAPA DE NALGA NOVILLITO X KG", ""), ("TAPA DE ASADO NOVILLITO  X KG", "")),
    (("QUESO AZUL BAVARIA X KG", "BAVARIA"), ("QUESO AZUL SANTA ROSA X KG", "SANTA ROSA")),
    # la marca está en una descripción y no en la otra: "coto" no es "coco" (91,7 de similitud)
    (("GRANOLA COTO PAQ 300 GRM", "COTO"), ("Granola de coco x 300 gr BSA-0.3-Kg", "SIN MARCA")),
    # T22: la marca propia escrita en la descripción sí es marca: Coto y Toledo son dos productos
    (("ARVEJAS SECAS REMOJADAS COTO LAT 300 GRM", "COTO"), ("ARVEJAS SECAS REMOJADAS", "TOLEDO")),
    (("SALSA COTO FILETTO LISTA", "COTO"), ("SALSA LISTA FILETTO CARREFOUR CLASSIC", "CARREFOUR CLASSIC")),
])
def test_matching_no_vincula_productos_distintos(a, b):
    assert vincular(prod("9:1", *a, empresas=("9",)), prod("12:1", *b, empresas=("12",))) == []


def test_matching_exige_el_mismo_tamano():
    a = prod("9:1", "CAFE MOLIDO X 500 GR", cantidad=0.5, empresas=("9",))
    b = prod("12:1", "CAFE MOLIDO X 250 GR", cantidad=0.25, empresas=("12",))
    assert vincular(a, b) == []


def test_matching_no_vincula_dentro_de_la_misma_empresa():
    """Dos códigos de una misma cadena son dos productos distintos, aunque se describan igual."""
    a = prod("9:1", "MANZANA X KG", empresas=("9",))
    b = prod("9:2", "MANZANA ROJA X KG", empresas=("9",))
    assert vincular(a, b) == []


def test_matching_respeta_el_umbral():
    a = prod("9:1", "LECHUGA MANTECOSA X KG.", empresas=("9",))
    b = prod("12:1", "LECHUGA MANTECA", empresas=("12",))
    assert vincular(a, b, umbral=99) == []
    assert len(vincular(a, b, umbral=90)) == 2


def test_un_producto_sin_ean_se_une_al_grupo_del_ean():
    """El EAN (vendido por varias cadenas) es el representante del grupo."""
    con_ean = prod("7790000000017", "ACELGA X KG", empresas=("9", "10"), ean="7790000000017")
    sin_ean = prod("12:1", "ACELGA", empresas=("12",))
    grupos = vincular(con_ean, sin_ean)
    assert {e.codigo: e.grupo for e in grupos} == {"7790000000017": "7790000000017", "12:1": "7790000000017"}


def test_agrupar_una_empresa_por_grupo():
    """b se parece a a y a c, pero a y c son de la misma cadena: c queda afuera del grupo."""
    a, b, c = prod("9:1", "A", empresas=("9",)), prod("12:1", "B", empresas=("12",)), prod("9:2", "C", empresas=("9",))
    grupos = agrupar([a, b, c], [Vinculo("12:1", "9:1", 95.0), Vinculo("12:1", "9:2", 93.0)])
    assert {e.codigo: (e.grupo, e.similitud) for e in grupos} == {"12:1": ("12:1", 95.0), "9:1": ("12:1", 95.0)}


def test_agrupar_nunca_une_dos_ean():
    e1 = prod("7790000000017", "X", empresas=("9",), ean="7790000000017")
    e2 = prod("7790000000024", "X", empresas=("10",), ean="7790000000024")
    s = prod("12:1", "X", empresas=("12",))
    grupos = agrupar([e1, e2, s], [Vinculo("12:1", "7790000000017", 92.0), Vinculo("12:1", "7790000000024", 96.0)])
    assert {e.codigo: e.grupo for e in grupos} == {"7790000000024": "7790000000024", "12:1": "7790000000024"}


def test_agrupar_no_depende_del_orden_de_los_vinculos():
    productos = [prod(f"{i}:1", "X", empresas=(str(i),)) for i in range(1, 6)]
    vinculos = [Vinculo("1:1", "2:1", 95.0), Vinculo("2:1", "3:1", 95.0), Vinculo("4:1", "5:1", 91.0),
                Vinculo("3:1", "4:1", 93.0)]
    assert agrupar(productos, vinculos) == agrupar(productos, vinculos[::-1])


# --- De punta a punta: ingesta con dos cadenas -------------------------------------------------

def _empresa(id_comercio: str, bandera: str, productos: list[str]) -> bytes:
    comercio = ("﻿id_comercio|id_bandera|comercio_cuit|comercio_razon_social|comercio_bandera_nombre|"
                "comercio_bandera_url|comercio_ultima_actualizacion|comercio_version_sepa\n"
                f"{id_comercio}|1|30000000000|{bandera} S.A.|{bandera}|http://x|2026-10-28T05:00:00-03:00|1.0\n")
    sucursales = ("﻿id_comercio|id_bandera|id_sucursal|sucursales_nombre|sucursales_tipo|sucursales_calle|"
                  "sucursales_numero|sucursales_latitud|sucursales_longitud|sucursales_observaciones|"
                  "sucursales_barrio|sucursales_codigo_postal|sucursales_localidad|sucursales_provincia\n"
                  f"{id_comercio}|1|1|Centro|Supermercado|Colon|2000|-38.0|-57.55|||7600|MAR DEL PLATA|AR-B\n")
    cabecera = ("﻿id_comercio|id_bandera|id_sucursal|id_producto|productos_ean|productos_descripcion|"
                "productos_cantidad_presentacion|productos_unidad_medida_presentacion|productos_marca|"
                "productos_precio_lista|productos_precio_referencia|productos_cantidad_referencia|"
                "productos_unidad_medida_referencia|productos_precio_unitario_promo1|productos_leyenda_promo1|"
                "productos_precio_unitario_promo2|productos_leyenda_promo2\n")
    filas = "".join(f"{id_comercio}|1|1|{p}|||||||\n" for p in productos)
    interno = io.BytesIO()
    with zipfile.ZipFile(interno, "w") as z:
        z.writestr("comercio.csv", comercio)
        z.writestr("sucursales.csv", sucursales)
        z.writestr("productos.csv", cabecera + filas)
    return interno.getvalue()


@pytest.fixture
def dos_cadenas(tmp_path):
    """Dos cadenas que venden pepino, queso cheddar, lechuga y bife sin EAN, más fideos con EAN."""
    vea = _empresa("9", "Vea", [
        "0000000000356|0|PEPINO|1|KGM||900.00",
        "0000000000400|0|queso cheddar LA SUERTE PAQ-1-Kg|1|KGM|LA SUERTE|9000.00",
        "0000000000500|0|BIFE ANCHO NOVILLITO|1|KGM||12000.00",
        "0000000000600|0|LECHUGA MANTECOSA X KG.|1|KGM|S/D|1500.00",
        "7790070318398|1|FIDEOS LUCCHETTI X 500 GRS|1|UNI|LUCCHETTI|1905.00",
    ])
    carrefour = _empresa("10", "Carrefour", [
        "2500000000001|0|PEPINO X KG|1|KGM|S/D|950.00",
        "2500000000002|0|QUESO CHEDDAR LA SUERTE X KGM|1|KGM|LA SUERTE|9500.00",
        "2500000000003|0|BIFE ANGOSTO DE NOVILLITO|1|KGM||13000.00",
        "2500000000004|0|LECHUGA MANTECA|1|KGM||1600.00",
        "7790070318398|1|FIDEOS LUCCHETTI X 500 GRS|1|UNI|LUCCHETTI|1990.00",
    ])
    ruta = tmp_path / "sepa_dos.zip"
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("2026-10-28/sepa_1_comercio-sepa-9_2026-10-28.zip", vea)
        z.writestr("2026-10-28/sepa_2_comercio-sepa-10_2026-10-28.zip", carrefour)
    return ruta


def _equivalencias(db):
    con = conectar(db)
    try:
        return con.execute("SELECT codigo, grupo FROM equivalencia ORDER BY codigo").fetchall(), huella(con)
    finally:
        con.close()


def test_matching_en_la_ingesta(dos_cadenas, tmp_path):
    reporte = secuencial.ejecutar(Fuente.archivo(dos_cadenas), tmp_path / "s.db", zona=Zona())
    filas, _ = _equivalencias(tmp_path / "s.db")
    assert filas == [("10:2500000000001", "10:2500000000001"), ("10:2500000000002", "10:2500000000002"),
                     ("10:2500000000004", "10:2500000000004"), ("9:0000000000356", "10:2500000000001"),
                     ("9:0000000000400", "10:2500000000002"), ("9:0000000000600", "10:2500000000004")]
    m = reporte.etapa("matching")   # el bife ancho y el angosto no se vinculan
    assert (m["entradas"], m["salidas"], m["descarte_sin_coincidencia"]) == (8, 6, 2)
    assert verificar_conteo(reporte)


def test_matching_determinista_con_procesos(dos_cadenas, tmp_path):
    """Mismos grupos en secuencial y repartiendo de a un producto por chunk entre 2 procesos (RNF-2.5)."""
    fuente = Fuente.archivo(dos_cadenas)
    s = secuencial.ejecutar(fuente, tmp_path / "s.db", zona=Zona())
    c = coordinador.ejecutar(fuente, tmp_path / "c.db", zona=Zona(), procesos=2, tam_chunk_matching=1)
    assert _equivalencias(tmp_path / "s.db") == _equivalencias(tmp_path / "c.db")
    assert s.etapa("matching") == c.etapa("matching")


def test_reingestar_no_duplica_equivalencias(dos_cadenas, tmp_path):
    fuente = Fuente.archivo(dos_cadenas)
    secuencial.ejecutar(fuente, tmp_path / "s.db", zona=Zona())
    antes = _equivalencias(tmp_path / "s.db")
    secuencial.ejecutar(fuente, tmp_path / "s.db", zona=Zona())
    assert _equivalencias(tmp_path / "s.db") == antes


def test_umbral_por_cli(dos_cadenas, tmp_path, capsys):
    db = tmp_path / "c.db"
    cli.main(["--db", str(db), "ingesta", "--archivo", str(dos_cadenas), "--secuencial", "--umbral", "100"])
    cli.main(["--db", str(db), "resumen"])
    # pepino y cheddar quedan idénticos al normalizar (100); la lechuga (93,8) ya no alcanza
    assert "Vinculados por similitud: 4 productos en 2 grupos" in capsys.readouterr().out
    cli.main(["--db", str(db), "ingesta", "--archivo", str(dos_cadenas), "--secuencial"])
    cli.main(["--db", str(db), "resumen"])
    assert "Vinculados por similitud: 6 productos en 3 grupos" in capsys.readouterr().out


# --- T22: precisión y recall sobre la muestra etiquetada a mano (RF-5.4) -------------------------

def _par(a, b, etiqueta, marca_a="", marca_b=""):
    return {"descripcion_a": a, "marca_a": marca_a, "empresas_a": "9", "descripcion_b": b, "marca_b": marca_b,
            "empresas_b": "12", "cantidad": "1.0", "unidad": "kg", "es_el_mismo": etiqueta}


def test_evaluar_cuenta_aciertos_y_errores():
    from benchmarks.evaluar_matching import evaluar
    filas = [
        _par("TOMATE PERITA X KG.", "TOMATE PERITA", "si"),                                  # VP
        _par("BIFE ANCHO NOVILLITO X KG", "BIFE ANGOSTO DE NOVILLITO", "no"),                # VN
        _par("QUESO PROVOLONE SANTA ROSA X KG", "Queso Provoleta SANTA ROSA HMA-1-Kg", "no",
             "SANTA ROSA", "SANTA ROSA"),                                                    # FP (92 puntos)
        _par("LECHUGA MANTECOSA X KG.", "LECHUGA MANTECA", "si"),                            # VP con 90, FN con 95
        _par("PEPINO", "PEPINO X KG", ""),                                                   # sin etiqueta: no cuenta
    ]
    assert evaluar(filas, 90) == {"umbral": 90, "vp": 2, "fp": 1, "fn": 0, "vn": 1, "precision": 0.667, "recall": 1.0}
    assert evaluar(filas, 95) == {"umbral": 95, "vp": 1, "fp": 0, "fn": 1, "vn": 2, "precision": 1.0, "recall": 0.5}


def test_generar_muestra_desde_la_base(base, tmp_path):
    from benchmarks.evaluar_matching import generar_muestra, leer_muestra
    salida = tmp_path / "muestra.csv"
    # Sin EAN y con otra cadena del mismo tamaño (1 kg): los dos tomates y la papa.
    assert generar_muestra(tmp_path / "c.db", salida, n=10) == 3
    filas = leer_muestra(salida)
    assert {f["descripcion_a"] for f in filas} == {"TOMATE PERITA", "TOMATES PERITA X KG", "PAPA CEPILLADA X KG"}
    tomate = next(f for f in filas if f["descripcion_a"] == "TOMATE PERITA")
    assert tomate["descripcion_b"] == "TOMATES PERITA X KG"            # el candidato más parecido
    assert all(f["es_el_mismo"] == "" for f in filas)
    filas[0]["es_el_mismo"] = "si"                                        # ya etiquetada: no se pisa
    with salida.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    with pytest.raises(SystemExit, match="ya tiene etiquetas"):
        generar_muestra(tmp_path / "c.db", salida, n=10)


def test_matching():
    """RNF-5.2: precisión y recall del matching con el umbral por defecto, sobre la muestra real
    etiquetada a mano (tests/datos/muestra_matching.csv). Objetivo: precisión >= 0,9 (un vínculo
    equivocado mezcla precios de productos distintos) y recall >= 0,7."""
    from benchmarks.evaluar_matching import MUESTRA, evaluar, leer_muestra
    if not MUESTRA.exists() or not any(f["es_el_mismo"].strip() for f in leer_muestra()):
        pytest.skip("la muestra todavía no está etiquetada (python benchmarks/evaluar_matching.py generar)")
    r = evaluar(leer_muestra())
    assert r["precision"] >= 0.9 and r["recall"] >= 0.7, r
