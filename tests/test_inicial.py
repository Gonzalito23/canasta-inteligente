"""La base que trae el repositorio: quien lo descarga puede usar el sistema sin bajar datos de SEPA."""
import zipfile

import pytest

from canasta import cli
from canasta.consultas import huella
from canasta.db import inicial
from canasta.db.conexion import conectar


def _huella(db):
    con = conectar(db)
    try:
        return huella(con)
    finally:
        con.close()


@pytest.fixture
def paquete(base, tmp_path, monkeypatch):  # `base` deja la base chica en tmp_path / "c.db"
    """La base chica empaquetada; la base principal es un archivo que todavía no existe."""
    destino = tmp_path / "inicial.zip"
    inicial.empaquetar_base(tmp_path / "c.db", destino)
    monkeypatch.setattr(inicial, "BASE_INICIAL", destino)
    monkeypatch.setattr(inicial, "DB_PRINCIPAL", tmp_path / "datos" / "principal.db")
    return destino


def test_restaurar_da_la_misma_base_que_se_empaqueto(paquete, tmp_path):
    assert inicial.restaurar_base(inicial.DB_PRINCIPAL) is True
    assert _huella(inicial.DB_PRINCIPAL) == _huella(tmp_path / "c.db")
    assert not inicial.DB_PRINCIPAL.with_name("principal.db.parcial").exists()


def test_restaurar_no_pisa_una_base_que_ya_existe(paquete):
    inicial.DB_PRINCIPAL.parent.mkdir()
    inicial.DB_PRINCIPAL.write_bytes(b"mis datos")
    assert inicial.restaurar_base(inicial.DB_PRINCIPAL) is False
    assert inicial.DB_PRINCIPAL.read_bytes() == b"mis datos"


def test_restaurar_solo_toca_la_base_principal(paquete, tmp_path):
    # Los tests, los benchmarks y --db usan bases propias, que tienen que arrancar vacías.
    otra = tmp_path / "otra.db"
    assert inicial.restaurar_base(otra) is False and not otra.exists()


def test_sin_paquete_no_hace_nada(paquete):
    paquete.unlink()
    assert inicial.restaurar_base(inicial.DB_PRINCIPAL) is False and not inicial.DB_PRINCIPAL.exists()


def test_paquete_danado_explica_que_hacer_y_no_deja_una_base_a_medias(paquete):
    paquete.write_bytes(b"esto no es un zip")
    with pytest.raises(SystemExit, match="descarg"):
        inicial.restaurar_base(inicial.DB_PRINCIPAL)
    assert not inicial.DB_PRINCIPAL.exists()
    assert not inicial.DB_PRINCIPAL.with_name("principal.db.parcial").exists()


def test_el_paquete_trae_un_solo_archivo(paquete):
    with zipfile.ZipFile(paquete) as z:
        assert z.namelist() == ["canasta.db"] and z.testzip() is None


def test_la_cli_restaura_la_base_la_primera_vez(paquete, capsys):
    cli.main(["--db", str(inicial.DB_PRINCIPAL), "resumen"])
    assert "Sucursales: 3" in capsys.readouterr().out


def test_initdb_crea_una_base_vacia_sin_restaurar(paquete, capsys):
    cli.main(["--db", str(inicial.DB_PRINCIPAL), "initdb"])
    cli.main(["--db", str(inicial.DB_PRINCIPAL), "resumen"])
    assert "Sucursales: 0" in capsys.readouterr().out


def test_la_cli_empaqueta_la_base(base, tmp_path, capsys):
    destino = tmp_path / "nuevo.zip"
    cli.main(["--db", str(tmp_path / "c.db"), "empaquetar", "--destino", str(destino)])
    assert destino.exists() and "nuevo.zip" in capsys.readouterr().out
