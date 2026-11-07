import sqlite3

from canasta.db.conexion import conectar, init_db
from canasta.models import Comercio, FilaNormalizada
from canasta.pipeline.escritor import Escritor


def _fila(comercio_id: str, descripcion: str) -> FilaNormalizada:
    return FilaNormalizada(comercio_id, "7790000000001", "7790000000001", descripcion, "M",
                           0.5, "kg", 100.0, None, "2026-10-28")


def _escribir_en_orden(db, orden: list[FilaNormalizada]) -> tuple[str, str]:
    init_db(db)
    con = conectar(db)
    e = Escritor(con)
    e.guardar_comercios([Comercio("9-1-1", "A", "x"), Comercio("9-1-2", "B", "y")])
    for f in orden:
        e.guardar_lote([f])
    fila = con.execute("SELECT descripcion, origen FROM producto").fetchone()
    con.close()
    return fila


def test_descripcion_no_depende_del_orden(tmp_path):
    """El mismo producto en dos sucursales: manda la de menor id, llegue primero o último."""
    a, b = _fila("9-1-1", "FIDEOS X 500 GRS"), _fila("9-1-2", "Fideos 500g")
    assert _escribir_en_orden(tmp_path / "1.db", [a, b]) == ("FIDEOS X 500 GRS", "9-1-1")
    assert _escribir_en_orden(tmp_path / "2.db", [b, a]) == ("FIDEOS X 500 GRS", "9-1-1")


def test_reingestar_corrige_el_producto(tmp_path):
    """Si cambia la normalización (por ejemplo, un pack mal calculado), volver a correr la ingesta
    sobre la misma base actualiza el producto: la misma sucursal de origen vuelve a mandar."""
    db = tmp_path / "c.db"
    init_db(db)
    for cantidad in (0.002, 0.04):     # "INFUSION 20X2GR": primero mal, después bien
        con = conectar(db)
        e = Escritor(con)
        e.guardar_comercios([Comercio("9-1-1", "A", "x"), Comercio("9-1-2", "A", "y")])
        # Llega primero otra sucursal de la cadena (origen mayor) y después la de origen.
        for comercio in ("9-1-2", "9-1-1"):
            f = _fila(comercio, "INFUSION LIMON 20X2GR")
            f.cantidad = cantidad
            e.guardar_lote([f])
        e.confirmar()
        con.close()
    con = conectar(db)
    assert con.execute("SELECT cantidad, origen FROM producto").fetchone() == (0.04, "9-1-1")
    con.close()


def _precios_confirmados(db) -> int:
    """Lo que ve otra conexión: solo lo que ya tuvo commit."""
    otra = sqlite3.connect(db)
    n = otra.execute("SELECT COUNT(*) FROM precio").fetchone()[0]
    otra.close()
    return n


def _fila_de(comercio_id: str, codigo: str) -> FilaNormalizada:
    return FilaNormalizada(comercio_id, codigo, codigo, "X", "M", 1.0, "un", 10.0, None, "2026-10-28")


def test_commit_agrupado_por_volumen(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    con = conectar(db)
    e = Escritor(con, filas_por_transaccion=3)
    with e.empresa():
        e.guardar_comercios([Comercio("9-1-1", "A", "x")])
        e.guardar_lote([_fila_de("9-1-1", "1"), _fila_de("9-1-1", "2")])
    assert _precios_confirmados(db) == 0          # 2 filas: todavía no llega a 3
    with e.empresa():
        e.guardar_lote([_fila_de("9-1-1", "3")])
    assert _precios_confirmados(db) == 3          # llegó a 3: commit de las dos empresas juntas
    with e.empresa():
        e.guardar_lote([_fila_de("9-1-1", "4")])
    e.confirmar()                                  # al terminar se confirma lo pendiente
    assert _precios_confirmados(db) == 4
    con.close()


def test_empresa_que_falla_no_queda_a_medias(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    con = conectar(db)
    e = Escritor(con, filas_por_transaccion=100)
    # Como en trabajo.escribir_resultado: sucursales y precios de la empresa dentro de empresa()
    try:
        with e.empresa():
            e.guardar_comercios([Comercio("9-1-1", "A", "x")])
            e.guardar_lote([_fila_de("9-1-1", "1")])
            raise RuntimeError("falla a mitad de la empresa")
    except RuntimeError:
        pass
    e.confirmar()
    assert con.execute("SELECT COUNT(*) FROM precio").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM comercio").fetchone()[0] == 0
    with e.empresa():                              # el caché se limpió: el producto se vuelve a crear bien
        e.guardar_comercios([Comercio("9-1-1", "A", "x")])
        e.guardar_lote([_fila_de("9-1-1", "1")])
    e.confirmar()
    assert _precios_confirmados(db) == 1
    con.close()


def test_migra_base_sin_columna_origen(tmp_path):
    db = tmp_path / "vieja.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE producto (id INTEGER PRIMARY KEY, codigo TEXT NOT NULL UNIQUE, ean TEXT, "
                "descripcion TEXT NOT NULL, marca TEXT, cantidad REAL, unidad TEXT, categoria TEXT)")
    con.execute("INSERT INTO producto (codigo, descripcion) VALUES ('x', 'viejo')")
    con.commit()
    con.close()
    init_db(db)
    con = conectar(db)
    assert con.execute("SELECT descripcion, origen FROM producto").fetchone() == ("viejo", None)
    con.close()
