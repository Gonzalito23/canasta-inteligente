from canasta.db.conexion import conectar
from canasta.pipeline import secuencial
from canasta.zona import Zona


def _contar(db, tabla):
    con = conectar(db)
    n = con.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]
    con.close()
    return n


def test_no_pierde_resultados(sepa_zip, tmp_path):
    c = secuencial.ejecutar(sepa_zip, tmp_path / "t.db", zona=Zona())
    assert c["zip_vacio"] == 1
    assert c["fuera_de_zona"] == 1           # la sucursal de Miramar
    assert c["descartada_columnas"] == 1
    assert c["en_zona"] == 4
    assert c["descarte_precio_invalido"] == 1
    assert c["guardadas"] == 3
    assert secuencial.verificar_conteo(c)


def test_idempotente(sepa_zip, tmp_path):
    db = tmp_path / "t.db"
    secuencial.ejecutar(sepa_zip, db, zona=Zona())
    secuencial.ejecutar(sepa_zip, db, zona=Zona())
    assert _contar(db, "precio") == 3
    assert _contar(db, "comercio") == 1


def test_sin_filtro_mismo_ean_un_producto(sepa_zip, tmp_path):
    db = tmp_path / "t.db"
    c = secuencial.ejecutar(sepa_zip, db, zona=None)
    assert c["guardadas"] == 4
    assert _contar(db, "producto") == 3      # los fideos de dos sucursales son el mismo producto
    assert _contar(db, "precio") == 4


def test_limite(sepa_zip, tmp_path):
    c = secuencial.ejecutar(sepa_zip, tmp_path / "t.db", zona=None, limite=2)
    assert c["en_zona"] == 2
