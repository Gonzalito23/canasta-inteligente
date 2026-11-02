from canasta.models import Reporte, contador_etapa, total_descartes


def test_contador_etapa():
    c = contador_etapa(entradas=10, salidas=7, precio_invalido=3, columnas=0)
    assert c == {"entradas": 10, "salidas": 7, "descarte_precio_invalido": 3}
    assert total_descartes(c) == 3


def test_sumar_reportes_de_varios_workers():
    a, b = Reporte(), Reporte()
    a.etapa("normalizacion").update(contador_etapa(entradas=5, salidas=4, precio_invalido=1))
    b.etapa("normalizacion").update(contador_etapa(entradas=3, salidas=3))
    b.etapa("escritura").update(contador_etapa(entradas=7, salidas=7))
    a.sumar(b)
    assert a.etapas["normalizacion"] == {"entradas": 8, "salidas": 7, "descarte_precio_invalido": 1}
    assert a.cuadra(("normalizacion", "escritura"))


def test_cuadra_detecta_etapa_desbalanceada():
    r = Reporte()
    r.etapa("lectura").update(contador_etapa(entradas=5, salidas=3, columnas=1))   # falta 1
    assert not r.cuadra()
