import io
import zipfile

import pytest

from canasta.db.conexion import conectar, init_db
from canasta.models import Comercio, Equivalencia, FilaNormalizada
from canasta.pipeline.escritor import Escritor

COMERCIO = (
    "﻿id_comercio|id_bandera|comercio_cuit|comercio_razon_social|comercio_bandera_nombre|"
    "comercio_bandera_url|comercio_ultima_actualizacion|comercio_version_sepa\n"
    "9|1|30590360763|Cencosud S.A.|Vea|http://x|2026-10-28T05:01:24-03:00|1.0\n"
    "\nÚltima actualización: 2026-10-28T05:01:24-03:00\n"
)

SUCURSALES = (
    "﻿id_comercio|id_bandera|id_sucursal|sucursales_nombre|sucursales_tipo|sucursales_calle|"
    "sucursales_numero|sucursales_latitud|sucursales_longitud|sucursales_observaciones|sucursales_barrio|"
    "sucursales_codigo_postal|sucursales_localidad|sucursales_provincia\n"
    "9|1|1|San Luis|Supermercado|San Luis|2500|-38.0016|-57.5502|||7600|MAR DEL PLATA|AR-B\n"
    "9|1|2|Miramar|Supermercado|Calle 21|1100|-38.2422|-57.7948|||7607|Miramar|AR-B\n"
    "\nÚltima actualización: 2026-10-28T05:01:24-03:00\n"
)

PRODUCTOS = (
    "﻿id_comercio|id_bandera|id_sucursal|id_producto|productos_ean|productos_descripcion|"
    "productos_cantidad_presentacion|productos_unidad_medida_presentacion|productos_marca|"
    "productos_precio_lista|productos_precio_referencia|productos_cantidad_referencia|"
    "productos_unidad_medida_referencia|productos_precio_unitario_promo1|productos_leyenda_promo1|"
    "productos_precio_unitario_promo2|productos_leyenda_promo2\n"
    "9|1|1|7790070318398|1|FIDEOS LUCCHETTI X 500 GRS|1|UNI|LUCCHETTI|1905.00|3810|500|GRM||||\n"
    "9|1|1|7790742656018|1|LECHE ENTERA|1|LT|LA SERENISIMA|1500.00|1500|1|LT|1200.00|Producto en Oferta||\n"
    "9|1|1|0000000000356|0|PEPINO|1|KGM||900.00|900|1|KGM||||\n"
    "9|1|1|7790000000001|1|PRODUCTO ROTO|1|UNI|X||||||||\n"
    "9|1|2|7790070318398|1|FIDEOS LUCCHETTI X 500 GRS|1|UNI|LUCCHETTI|2000.00|4000|500|GRM||||\n"
    "fila|con|columnas|de|menos\n"
    "\x00\nÚltima actualización: 2026-10-28T05:01:59-03:00\n"
)


@pytest.fixture
def sepa_zip(tmp_path):
    """ZIP diario mínimo con la misma estructura anidada que el real."""
    interno = io.BytesIO()
    with zipfile.ZipFile(interno, "w") as z:
        z.writestr("comercio.csv", COMERCIO)
        z.writestr("sucursales.csv", SUCURSALES)
        z.writestr("productos.csv", PRODUCTOS)
    ruta = tmp_path / "sepa_test.zip"
    with zipfile.ZipFile(ruta, "w") as z:
        z.writestr("2026-10-28/", "")
        z.writestr("2026-10-28/sepa_1_comercio-sepa-9_2026-10-28.zip", interno.getvalue())
        z.writestr("2026-10-28/sepa_2_comercio-sepa-36_2026-10-28.zip", b"")
    return ruta


def _fila(comercio, codigo, descripcion, cantidad, unidad, precio, ean=True, promo=None):
    return FilaNormalizada(comercio, codigo, codigo if ean else None, descripcion, "", cantidad, unidad,
                           precio, promo, "2026-10-28")


@pytest.fixture
def base(tmp_path):
    """Base chica para el optimizador y la web, en tmp_path / "c.db": tres cadenas (9, 10, 12),
    una sucursal cada una. Los totales esperados están calculados en test_optimizador.py."""
    db = tmp_path / "c.db"
    init_db(db)
    con = conectar(db)
    e = Escritor(con)
    # Coordenadas reales de la zona: desde San Luis y Alberti (-38.0, -57.55), Vea queda a ~0,2 km,
    # Carrefour a ~5,7 km y Coto a ~9,3 km (las usan los tests de sucursales cercanas).
    e.guardar_comercios([Comercio("9-1-1", "Vea", "Vea Centro", lat=-38.0016, lon=-57.5502),
                         Comercio("10-1-1", "Carrefour", "Carrefour Constitución", lat=-37.9539, lon=-57.5792),
                         Comercio("12-1-1", "Coto", "Coto Juan B. Justo", lat=-38.0794, lon=-57.5833)])
    e.guardar_lote([
        # leche: la de 3 cadenas debe ganarle a la de 1, aunque sea más cara
        _fila("9-1-1", "7790000000011", "LECHE ENTERA SERENISIMA 1 L", 1.0, "l", 1500),
        _fila("10-1-1", "7790000000011", "LECHE ENTERA SERENISIMA 1 L", 1.0, "l", 1450, promo=1300),
        _fila("12-1-1", "7790000000011", "LECHE ENTERA SERENISIMA 1 L", 1.0, "l", 1600),
        _fila("9-1-1", "7790000000028", "LECHE ENTERA CASANTO 1 L", 1.0, "l", 1100),
        _fila("9-1-1", "7790000000035", "LECHE ENTERA SERENISIMA 500 ML", 0.5, "l", 900),
        # azúcar: la gaseosa "sin azúcar" está en más cadenas, pero no es azúcar
        _fila("9-1-1", "7790000000042", "GASEOSA COLA SIN AZUCAR 1.5 L", 1.5, "l", 2000),
        _fila("10-1-1", "7790000000042", "GASEOSA COLA SIN AZUCAR 1.5 L", 1.5, "l", 2100),
        _fila("12-1-1", "7790000000042", "GASEOSA COLA SIN AZUCAR 1.5 L", 1.5, "l", 2050),
        _fila("10-1-1", "7790000000059", "AZÚCAR LEDESMA X 1 KG", 1.0, "kg", 1200),
        # "papa" es la verdura, no las papas fritas que venden las tres cadenas
        _fila("9-1-1", "7790000000066", "PAPAS FRITAS QUESO PRINGLES X 109 GRS", 0.109, "kg", 4000),
        _fila("10-1-1", "7790000000066", "PAPAS FRITAS QUESO PRINGLES X 109 GRS", 0.109, "kg", 4100),
        _fila("12-1-1", "7790000000066", "PAPAS FRITAS QUESO PRINGLES X 109 GRS", 0.109, "kg", 3900),
        _fila("12-1-1", "12:2000000000001", "PAPA CEPILLADA X KG", 1.0, "kg", 900, ean=False),
        # tomate sin EAN, unido por el matching entre Vea y Coto
        _fila("9-1-1", "9:0000000000373", "TOMATE PERITA", 1.0, "kg", 2000, ean=False),
        _fila("12-1-1", "12:2000683000005", "TOMATES PERITA X KG", 1.0, "kg", 1800, ean=False),
    ])
    e.guardar_equivalencias([Equivalencia("12:2000683000005", "12:2000683000005", 100.0),
                             Equivalencia("9:0000000000373", "12:2000683000005", 100.0)])
    e.confirmar()
    yield con
    con.close()
