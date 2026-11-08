"""T19: el problema real de Ctrl+C con el pool de procesos, reproducido antes y después (RNF-5.4)."""
import sys

import pytest

from benchmarks import problema_ctrl_c

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="usa CTRL_BREAK_EVENT de Windows")


def test_sin_la_correccion_ctrl_c_rompe_el_pool(tmp_path):
    """Antes: los procesos del pool mueren con la señal y la ingesta termina con error."""
    r = problema_ctrl_c.interrumpir("antes", tmp_path)
    assert r["codigo_salida"] != 0 and r["pool_roto"] and not r["conteo_ok"], r["salida"]


def test_con_la_correccion_ctrl_c_es_un_apagado_ordenado(tmp_path):
    """Después: el pool sigue entero, se guarda todo lo descargado y el conteo cuadra."""
    r = problema_ctrl_c.interrumpir("despues", tmp_path)
    assert r["codigo_salida"] == 0 and not r["pool_roto"] and r["conteo_ok"] and r["base_sana"], r["salida"]
