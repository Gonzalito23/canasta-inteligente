from canasta.db.conexion import conectar
from canasta.models import Fuente
from canasta.pipeline import secuencial
from canasta.pipeline.trabajo import verificar_conteo
from canasta.zona import Zona


def _contar(db, tabla):
    con = conectar(db)
    n = con.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]
    con.close()
    return n


def test_no_pierde_resultados(sepa_zip, tmp_path):
    r = secuencial.ejecutar(Fuente.archivo(sepa_zip), tmp_path / "t.db", zona=Zona())
    e = r.etapas
    assert e["archivos"] == {"entradas": 2, "salidas": 1, "descarte_vacio": 1}
    assert e["sucursales"] == {"entradas": 2, "salidas": 1, "descarte_fuera_de_zona": 1}   # Miramar
    # 6 filas de datos: 4 de la sucursal en zona, 1 de Miramar y 1 con columnas de menos
    assert e["lectura"] == {"entradas": 6, "salidas": 4, "descarte_fuera_de_zona": 1, "descarte_columnas": 1}
    assert e["normalizacion"] == {"entradas": 4, "salidas": 3, "descarte_precio_invalido": 1}
    assert e["escritura"] == {"entradas": 3, "salidas": 3}
    assert verificar_conteo(r)


def test_verificar_conteo_detecta_perdidas(sepa_zip, tmp_path):
    r = secuencial.ejecutar(Fuente.archivo(sepa_zip), tmp_path / "t.db", zona=Zona())
    r.etapa("escritura")["salidas"] -= 1             # una fila que "se perdió" al guardar
    assert not verificar_conteo(r)
    r.etapa("escritura")["salidas"] += 1
    r.etapa("normalizacion")["entradas"] += 1        # entra a normalizar algo que la lectura no emitió
    r.etapa("normalizacion")["salidas"] += 1
    assert not verificar_conteo(r)


def test_idempotente(sepa_zip, tmp_path):
    db = tmp_path / "t.db"
    secuencial.ejecutar(Fuente.archivo(sepa_zip), db, zona=Zona())
    secuencial.ejecutar(Fuente.archivo(sepa_zip), db, zona=Zona())
    assert _contar(db, "precio") == 3
    assert _contar(db, "comercio") == 1


def test_sin_filtro_mismo_ean_un_producto(sepa_zip, tmp_path):
    db = tmp_path / "t.db"
    r = secuencial.ejecutar(Fuente.archivo(sepa_zip), db, zona=None)
    assert r.etapas["escritura"]["salidas"] == 4
    assert _contar(db, "producto") == 3      # los fideos de dos sucursales son el mismo producto
    assert _contar(db, "precio") == 4


def test_limite(sepa_zip, tmp_path):
    r = secuencial.ejecutar(Fuente.archivo(sepa_zip), tmp_path / "t.db", zona=None, limite=2)
    assert r.etapas["lectura"]["salidas"] == 2
    assert r.etapas["normalizacion"]["entradas"] == 2
    assert r.cuadra(("normalizacion", "escritura"))
