"""T10: cada etapa deja en el log su inicio, su fin y sus contadores (RNF-9.5)."""
import logging

from canasta import cli
from canasta.models import Fuente
from canasta.pipeline import coordinador, secuencial
from canasta.zona import Zona


def test_secuencial_registra_contadores(sepa_zip, tmp_path, caplog):
    with caplog.at_level(logging.INFO, logger="canasta"):
        secuencial.ejecutar(Fuente.archivo(sepa_zip), tmp_path / "s.db", zona=Zona())
    texto = caplog.text
    assert "Ingesta secuencial: inicio" in texto
    for etapa in ("lectura", "normalizacion", "escritura"):
        assert f"Etapa {etapa}: entradas=" in texto
    assert "conteo OK" in texto


def test_concurrente_registra_inicio_y_fin_de_etapas(sepa_zip, tmp_path, caplog):
    with caplog.at_level(logging.INFO, logger="canasta"):
        coordinador.ejecutar(Fuente.archivo(sepa_zip), tmp_path / "c.db", zona=Zona(), procesos=1)
    texto = caplog.text
    for mensaje in ("Productor: inicio", "Productor: fin", "Escritor: inicio", "Escritor: fin", "conteo OK"):
        assert mensaje in texto


def test_nivel_por_defecto_no_ensucia_la_salida(sepa_zip, tmp_path, capsys, caplog):
    """Sin --log, la CLI solo muestra la tabla: los mensajes INFO no aparecen."""
    caplog.set_level(logging.WARNING)
    cli.main(["--db", str(tmp_path / "c.db"), "ingesta", "--archivo", str(sepa_zip), "--secuencial"])
    assert "Etapa lectura: entradas=" not in caplog.text
    assert "conteo OK" in capsys.readouterr().out
