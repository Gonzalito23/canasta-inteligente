import io
import zipfile

import pytest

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
