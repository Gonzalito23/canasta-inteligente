from canasta.db.conexion import conectar, init_db


def test_schema_se_crea(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    con = conectar(db)
    tablas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert {"comercio", "producto", "precio"} <= tablas
