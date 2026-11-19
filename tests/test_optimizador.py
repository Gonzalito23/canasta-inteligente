"""T14: lista de compras y optimizador secuencial (RF-8.1 a RF-8.4, RF-8.6 y RF-8.7).

Los casos chicos están resueltos a mano en los comentarios (RNF-5.2).
"""
import random
import time

import pytest

from canasta.db.conexion import init_db
from canasta.models import Canasta, Cercania, Comercio, ItemLista, ItemResuelto, SinSucursalesCerca
from canasta.optimizador.cargador import cargar_canasta, leer_lista, resolver
from canasta.optimizador.optimizador import evaluar_combinaciones, optimizar

# --- Lista de compras (RF-8.1) -------------------------------------------------------------------


@pytest.mark.parametrize("texto, esperado", [
    ("2 x leche entera 1 l", [ItemLista("leche entera 1 l", 2)]),
    ("3x yerba", [ItemLista("yerba", 3)]),
    ("leche", [ItemLista("leche", 1)]),
    ("  pan  \n\n# un comentario\nfideos 500 g\n", [ItemLista("pan", 1), ItemLista("fideos 500 g", 1)]),
    ("1,5 l gaseosa", [ItemLista("1,5 l gaseosa", 1)]),     # el tamaño no es una cantidad
])
def test_leer_lista(texto, esperado):
    assert leer_lista(texto) == esperado


# --- Optimizador: casos a mano -------------------------------------------------------------------
#
#              A      B      C
#   leche   1000    900   1100
#   pan (x2) 500    600     -     <- C no tiene pan
#   yerba   3000   3200   2500
#
# Penalización por defecto = el precio más caro de la zona: leche 1100, pan 600, yerba 3200.
# Modo A:  A = 1000 + 2*500 + 3000 = 5000
#          B =  900 + 2*600 + 3200 = 5300
#          C = 1100 + 2*600 + 2500 = 4800   (pan penalizado)
# Promedio = 15100 / 3 = 5033,33; más cara = 5300.

PRECIOS = [[1000, 900, 1100], [500, 600, None], [3000, 3200, 2500]]


def canasta(precios=PRECIOS, cantidades=(1, 2, 1), ids=("A", "B", "C")):
    nombres = ("leche", "pan", "yerba", "arroz", "aceite")
    items = [ItemResuelto(ItemLista(nombres[i % 5], q), f"cod{i}", nombres[i % 5].upper(), 1.0, "un")
             for i, q in enumerate(cantidades)]
    return Canasta(items, [Comercio(i, f"Cadena {i}", f"Sucursal {i}") for i in ids],
                   [list(fila) for fila in precios], [])


def test_optimizador():
    """k = 2, sin costo fijo:
    {A,B} = 900 + 1000 + 3000 = 4900;  {A,C} = 1000 + 1000 + 2500 = 4500;  {B,C} = 900 + 1200 + 2500 = 4600.
    Gana {A,C}: leche y pan en A, yerba en C."""
    r = optimizar(canasta(), k=2)
    assert r.mejor.sucursales == ("A", "C")
    assert r.mejor.total == pytest.approx(4500)
    assert [(c.sucursal, c.precio, c.subtotal) for c in r.mejor.detalle] == [
        ("A", 1000, 1000), ("A", 500, 1000), ("C", 2500, 2500)]
    assert r.mejor_unica.sucursales == ("C",) and r.mejor_unica.total == pytest.approx(4800)
    assert r.mejor_unica.faltantes == 1
    assert [o.sucursales for o in r.ranking] == [("C",), ("A",), ("B",)]
    assert r.promedio == pytest.approx(5033.333, abs=0.01) and r.mas_cara == pytest.approx(5300)
    assert r.ahorro_vs_unica == pytest.approx(300)
    assert r.ahorro_vs_promedio == pytest.approx(533.333, abs=0.01)
    assert r.ahorro_vs_mas_cara == pytest.approx(800)


def test_modo_a_es_k_1():
    r = optimizar(canasta(), k=1)
    assert r.mejor.sucursales == ("C",) and r.mejor.total == pytest.approx(4800)
    pan = r.mejor.detalle[1]
    assert (pan.sucursal, pan.precio, pan.subtotal) == (None, None, 1200)   # faltante: 2 x 600


def test_k_3():
    """{A,B,C}: leche en B (900), pan en A (2 x 500), yerba en C (2500) = 4400."""
    r = optimizar(canasta(), k=3)
    assert r.mejor.sucursales == ("A", "B", "C") and r.mejor.total == pytest.approx(4400)


def test_costo_fijo_por_sucursal_adicional():
    """Con 400 por sucursal adicional: {A,C} = 4900, {B,C} = 5000; gana C sola (4800)."""
    r = optimizar(canasta(), k=2, costo_fijo=400)
    assert r.mejor.sucursales == ("C",) and r.mejor.total == pytest.approx(4800)


def test_empate_gana_la_de_menos_sucursales():
    """Con 300: {A,C} = 4500 + 300 = 4800, igual que C sola. Gana la de menos sucursales (RF-8.7)."""
    r = optimizar(canasta(), k=2, costo_fijo=300)
    assert r.mejor.sucursales == ("C",)


def test_empate_gana_el_menor_id():
    """B y C tienen los mismos precios: gana B (RF-8.7)."""
    r = optimizar(canasta(precios=[[10, 5, 5], [10, 5, 5]], cantidades=(1, 1)), k=1)
    assert r.mejor.sucursales == ("B",)
    assert [o.sucursales for o in r.ranking] == [("B",), ("C",), ("A",)]


def test_penalizacion_fija():
    """Con penalización 1000 por unidad faltante: C = 1100 + 2*1000 + 2500 = 5600; gana A (5000)."""
    r = optimizar(canasta(), k=1, penalizacion=1000)
    assert r.mejor.sucursales == ("A",) and r.mejor_unica.total == pytest.approx(5000)
    assert r.ranking[-1].sucursales == ("C",) and r.ranking[-1].total == pytest.approx(5600)


def test_solo_combina_las_m_candidatas():
    """Con m = 2 se combinan solo C y A (las dos mejores del modo A)."""
    r = optimizar(canasta(), k=3, m=2)
    assert r.mejor.sucursales == ("A", "C") and r.mejor.total == pytest.approx(4500)


def test_evaluar_combinaciones_es_la_unidad_de_trabajo():
    """Lo que T15 reparte en chunks: devuelve la mejor combinación del chunk con su clave."""
    precios = ((1000, 900, 1100), (1000, 1200, None), (3000, 3200, 2500))   # pan ya multiplicado x2
    penalizaciones = (1100, 1200, 3200)
    clave, combinacion = evaluar_combinaciones([(0, 1), (1, 2)], precios, penalizaciones, 0.0)
    assert combinacion == (1, 2) and clave[0] == pytest.approx(4600)


def test_sin_items_encontrados():
    with pytest.raises(ValueError, match="ningún ítem"):
        optimizar(Canasta([], [Comercio("A", "Cadena", "Suc")], [], [ItemLista("unicornio", 1)]))


def test_responde_rapido_con_40_items_k3_m30():
    """RNF-4.2: 40 ítems, k = 3, M = 30 en menos de 5 s."""
    rnd = random.Random(42)
    ids = [f"S{i:02d}" for i in range(30)]
    precios = [[rnd.choice([None, *[rnd.uniform(500, 5000)] * 9]) for _ in ids] for _ in range(40)]
    t0 = time.perf_counter()
    r = optimizar(canasta(precios, cantidades=[1] * 40, ids=ids), k=3, m=30)
    assert time.perf_counter() - t0 < 5
    assert len(r.mejor.sucursales) <= 3


# --- Cargador: resolver ítems contra la base (RF-8.2); la base chica está en conftest.py --------


def test_resolver_prefiere_el_que_venden_mas_cadenas(base):
    resueltos, faltan = resolver(base, [ItemLista("leche entera 1 l", 2)])
    assert [r.codigo for r in resueltos] == ["7790000000011"] and faltan == []
    assert resueltos[0].item.cantidad == 2


def test_resolver_respeta_el_tamano(base):
    resueltos, _ = resolver(base, [ItemLista("leche entera 500 ml", 1)])
    assert resueltos[0].codigo == "7790000000035"


def test_resolver_prefiere_el_que_empieza_con_la_palabra(base):
    resueltos, _ = resolver(base, [ItemLista("azucar", 1)])
    assert resueltos[0].codigo == "7790000000059"     # sin tildes y no la gaseosa


def test_resolver_prefiere_la_descripcion_mas_parecida(base):
    """Las papas fritas están en más cadenas, pero "PAPA CEPILLADA" se parece mucho más a "papa"."""
    resueltos, _ = resolver(base, [ItemLista("papa", 1)])
    assert resueltos[0].codigo == "12:2000000000001"


def test_resolver_plural_y_no_encontrados(base):
    resueltos, faltan = resolver(base, [ItemLista("tomate perita", 1), ItemLista("unicornio", 1),
                                        ItemLista("leche entera 3 l", 1)])
    assert len(resueltos) == 1 and faltan == [ItemLista("unicornio", 1), ItemLista("leche entera 3 l", 1)]


def test_cargar_canasta_y_optimizar(base):
    """Leche (promo de Carrefour: 1300), azúcar (solo Carrefour) y tomate (grupo Vea + Coto).
    Penalizaciones: leche 1600, azúcar 1200, tomate 2000.
    Modo A: Carrefour = 2*1300 + 1200 + 2000 (falta tomate) = 5800
            Coto      = 2*1600 + 1200 (falta) + 1800      = 6200
            Vea       = 2*1500 + 1200 (falta) + 2000      = 6200
    k = 2: {Carrefour, Coto} = 2600 + 1200 + 1800 = 5600."""
    c = cargar_canasta(base, leer_lista("2 x leche entera 1 l\nazucar\ntomate perita\nunicornio"))
    assert [s.id for s in c.sucursales] == ["10-1-1", "12-1-1", "9-1-1"]
    assert c.no_encontrados == [ItemLista("unicornio", 1)]
    r = optimizar(c, k=2)
    assert r.mejor_unica.sucursales == ("10-1-1",) and r.mejor_unica.total == pytest.approx(5800)
    assert r.mejor.sucursales == ("10-1-1", "12-1-1") and r.mejor.total == pytest.approx(5600)
    tomate = r.mejor.detalle[2]
    assert (tomate.sucursal, tomate.precio, tomate.precio_por_unidad) == ("12-1-1", 1800, 1800)


# --- T15: optimizador paralelo (RF-8.5) ----------------------------------------------------------

def _canasta_al_azar(items, sucursales, semilla, precios_posibles=None):
    """Precios al azar; con `precios_posibles` chico hay muchos empates entre combinaciones."""
    rnd = random.Random(semilla)
    ids = [f"S{i:02d}" for i in range(sucursales)]
    valores = precios_posibles or [round(rnd.uniform(500, 5000), 2) for _ in range(50)]
    precios = [[None if rnd.random() < 0.15 else rnd.choice(valores) for _ in ids] for _ in range(items)]
    for fila in precios:                      # cada ítem se vende en al menos una sucursal
        fila[0] = fila[0] or valores[0]
    return canasta(precios, cantidades=[rnd.randint(1, 3) for _ in range(items)], ids=ids)


@pytest.mark.parametrize("semilla, precios_posibles", [(1, None), (2, None), (3, [100, 200])])
def test_paralelo_igual_al_secuencial(semilla, precios_posibles):
    """Mismo resultado con 1 proceso y repartiendo chunks de 7 combinaciones entre 2 procesos,
    también cuando muchas combinaciones empatan (el desempate no depende del reparto)."""
    c = _canasta_al_azar(12, 10, semilla, precios_posibles)
    secuencial = optimizar(c, k=3, m=10, costo_fijo=50)
    paralelo = optimizar(c, k=3, m=10, costo_fijo=50, procesos=2, tam_chunk=7, min_paralelo=0)
    assert paralelo == secuencial


def test_poco_trabajo_no_levanta_procesos(monkeypatch):
    """Por debajo de `min_paralelo` (combinaciones x ítems), arrancar procesos cuesta más que
    calcular (E4). Acá: 6 combinaciones x 3 ítems = 18."""
    from canasta.optimizador import optimizador as modulo

    def no_usar(*args, **kwargs):
        raise AssertionError("no debía usar el pool")
    monkeypatch.setattr(modulo, "ProcessPoolExecutor", no_usar)
    r = optimizar(canasta(), k=2, procesos=4, min_paralelo=19)
    assert r.mejor.sucursales == ("A", "C")


# --- T16: comando optimizar (RF-8.6, RF-9.1, RF-9.3) --------------------------------------------

def _optimizar_cli(base, tmp_path, capsys, *opciones, lista="2 x leche entera 1 l\nazucar\ntomate perita\nunicornio\n"):
    from canasta import cli
    archivo = tmp_path / "lista.txt"
    archivo.write_text(lista, encoding="utf-8")
    cli.main(["--db", str(tmp_path / "c.db"), "optimizar", str(archivo), *opciones])
    return capsys.readouterr().out


def test_cli_optimizar(base, tmp_path, capsys):
    """El mismo caso de test_cargar_canasta_y_optimizar: {Carrefour, Coto} = $5.600 frente a
    Carrefour sola $5.800, promedio (5800 + 6200 + 6200) / 3 = $6.066,67 y la más cara $6.200."""
    salida = _optimizar_cli(base, tmp_path, capsys, "--k", "2")
    assert "Mejor opción: $5.600,00 en 2 sucursales" in salida
    assert "Carrefour Constitución" in salida and "Coto Juan B. Justo" in salida
    assert "No encontrados: unicornio" in salida
    assert "LECHE ENTERA SERENISIMA 1 L" in salida and "$1.300,00" in salida
    assert "frente a la mejor sucursal única (Carrefour Constitución, $5.800,00): $200,00" in salida
    assert "frente al promedio de 3 sucursales ($6.066,67): $466,67" in salida
    assert "frente a la más cara (" in salida and "$6.200,00): $600,00" in salida
    assert "Fuente: SEPA / Precios Claros, Secretaría de Comercio (CC BY 4.0)" in salida
    assert "precios informados por las cadenas" in salida


def test_cli_optimizar_k_1_muestra_faltantes(base, tmp_path, capsys):
    salida = _optimizar_cli(base, tmp_path, capsys, "--k", "1")
    assert "Mejor opción: $5.800,00 en 1 sucursal" in salida
    assert "no se consigue" in salida          # el tomate no está en Carrefour


@pytest.mark.parametrize("opciones, mensaje", [
    (("--k", "4"), "--k va de 1 a 3"),
    (("--m", "0"), "--m tiene que ser al menos 1"),
    (("--cerca", "-38.0", "-57.55"), "--cerca y --cercanas van juntas"),
    (("--cercanas", "2"), "--cerca y --cercanas van juntas"),
    (("--cerca", "200", "-57.55", "--cercanas", "2"), "--cerca va como LAT LON"),
    (("--cerca", "-38.0", "-57.55", "--cercanas", "0"), "--cercanas tiene que ser al menos 1"),
    (("--cerca", "-34.61", "-58.43", "--cercanas", "5"), "No hay sucursales a menos de 20 km"),
])
def test_cli_optimizar_valida_opciones(base, tmp_path, capsys, opciones, mensaje):
    with pytest.raises(SystemExit, match=mensaje):
        _optimizar_cli(base, tmp_path, capsys, *opciones)


def test_cli_optimizar_cercanas(base, tmp_path, capsys):
    """El caso de test_optimizar_solo_en_las_cercanas: Coto queda afuera y gana Carrefour sola."""
    salida = _optimizar_cli(base, tmp_path, capsys, "--k", "2", "--cerca", "-38.0", "-57.55", "--cercanas", "2")
    assert "Comparando en tus 2 sucursales más cercanas (la más lejana, a 5,7 km)." in salida
    assert "Mejor opción: $5.800,00 en 1 sucursal" in salida
    assert "Coto" not in salida


def test_cli_optimizar_lista_inexistente(tmp_path):
    from canasta import cli
    init_db(tmp_path / "c.db")
    with pytest.raises(SystemExit, match="No existe la lista"):
        cli.main(["--db", str(tmp_path / "c.db"), "optimizar", str(tmp_path / "no.txt")])


def test_cli_optimizar_nada_encontrado(base, tmp_path, capsys):
    with pytest.raises(SystemExit, match="ningún ítem"):
        _optimizar_cli(base, tmp_path, capsys, lista="unicornio\n")


# --- Sugerencias mientras se escribe y optimizar por producto (la web) ---------------------------

def test_sugerir_empieza_por_lo_que_venden_mas_cadenas(base):
    from canasta.optimizador.cargador import IndiceProductos
    s = IndiceProductos.desde(base).sugerir("le")
    assert s[0].codigo == "7790000000011" and s[0].cadenas == 3 and s[0].desde == 1300   # promo de Carrefour
    assert s[-1].descripcion == "AZÚCAR LEDESMA X 1 KG"       # "ledesma" empieza con "le", pero no la descripción


def test_sugerir_se_afina_con_cada_letra(base):
    from canasta.optimizador.cargador import IndiceProductos
    indice = IndiceProductos.desde(base)
    assert len(indice.sugerir("leche")) == 3
    assert [s.descripcion for s in indice.sugerir("leche cas")] == ["LECHE ENTERA CASANTO 1 L"]
    assert [s.codigo for s in indice.sugerir("leche entera 500 ml")] == ["7790000000035"]
    assert indice.sugerir("") == [] and indice.sugerir("unicornio") == []


def test_sugerir_muestra_una_vez_cada_grupo(base):
    """Los dos tomates (Vea y Coto) son un grupo del matching: una sola sugerencia, con el precio
    más barato del grupo y las dos cadenas."""
    from canasta.optimizador.cargador import IndiceProductos
    s = IndiceProductos.desde(base).sugerir("tomat")
    assert len(s) == 1 and s[0].cadenas == 2 and s[0].desde == 1800


def test_optimizar_por_productos_elegidos(base):
    """Los mismos tres productos que en test_cargar_canasta_y_optimizar, elegidos por código: el
    tomate por el código de Vea, que está en el grupo de Coto."""
    from canasta.optimizador.servicio import optimizar_productos
    r = optimizar_productos(base, [("7790000000011", 2), ("7790000000059", 1), ("9:0000000000373", 1),
                                   ("0000000000000", 1)], k=2)
    assert r.mejor.sucursales == ("10-1-1", "12-1-1") and r.mejor.total == pytest.approx(5600)
    assert r.mejor.detalle[0].item.item == ItemLista("LECHE ENTERA SERENISIMA 1 L", 2)
    assert r.no_encontrados == [ItemLista("0000000000000", 1)]


# --- Solo las sucursales más cercanas a quien compra (el mapa de la web) ------------------------

DESDE_SAN_LUIS = (-38.0, -57.55)     # Vea a ~0,2 km, Carrefour a ~5,7 km, Coto a ~9,3 km


def test_optimizar_solo_en_las_cercanas(base):
    """Con las 2 más cercanas, Coto queda afuera: el tomate solo está en Vea (2000).
    Modo A: Carrefour = 2*1300 + 1200 + 2000 (falta tomate) = 5800; Vea = 2*1500 + 1200 (falta) + 2000 = 6200.
    k = 2: {Carrefour, Vea} = 2600 + 1200 + 2000 = 5800, igual que Carrefour sola: gana la de menos sucursales."""
    from canasta.optimizador.servicio import optimizar_lista
    r = optimizar_lista(base, "2 x leche entera 1 l\nazucar\ntomate perita\n", k=2,
                        cercania=Cercania(*DESDE_SAN_LUIS, 2))
    assert [s.comercio.id for s in r.cercanas] == ["9-1-1", "10-1-1"]
    assert r.cercanas[0].distancia_km < r.cercanas[1].distancia_km
    assert [o.sucursales[0] for o in r.ranking] == ["10-1-1", "9-1-1"]
    assert r.mejor.sucursales == ("10-1-1",) and r.mejor.total == pytest.approx(5800)


def test_sin_cercania_compara_en_todas(base):
    from canasta.optimizador.servicio import optimizar_lista
    r = optimizar_lista(base, "2 x leche entera 1 l\n", k=1)
    assert r.cercanas == [] and len(r.ranking) == 3


def test_optimizar_productos_con_cercania(base):
    from canasta.optimizador.servicio import optimizar_productos
    r = optimizar_productos(base, [("7790000000011", 1)], cercania=Cercania(*DESDE_SAN_LUIS, 1))
    assert r.mejor.sucursales == ("9-1-1",) and [s.comercio.id for s in r.cercanas] == ["9-1-1"]


def test_cercanas_sin_un_producto_suma_su_precio_mas_caro_en_la_zona(base):
    """Con solo Vea (la más cercana), el azúcar (solo lo vende Carrefour) falta en todas las
    candidatas: se suma su precio más caro en la zona (RF-8.3), 1200, en vez de fallar.
    Vea: 2*1500 + 1200 = 4200."""
    from canasta.optimizador.servicio import optimizar_lista
    r = optimizar_lista(base, "2 x leche entera 1 l\nazucar\n", k=1, cercania=Cercania(*DESDE_SAN_LUIS, 1))
    assert r.mejor.sucursales == ("9-1-1",) and r.mejor.total == pytest.approx(4200)
    assert r.mejor.faltantes == 1


def test_las_cercanas_no_venden_la_lista(base):
    """La única cercana es Coto, y la leche Casanto solo la vende Vea."""
    from canasta.optimizador.servicio import optimizar_lista
    with pytest.raises(ValueError, match="Tu sucursal más cercana no vende estos productos"):
        optimizar_lista(base, "leche entera casanto\n", cercania=Cercania(-38.0794, -57.5833, 1))


def test_sin_sucursales_a_menos_de_20_km(base):
    """Desde Buenos Aires (donde suele ubicar el navegador de una computadora) no hay ninguna."""
    from canasta.optimizador.servicio import optimizar_lista
    with pytest.raises(SinSucursalesCerca, match="No hay sucursales a menos de 20 km"):
        optimizar_lista(base, "2 x leche entera 1 l\n", cercania=Cercania(-34.61, -58.43, 5))


def test_sugerir_usa_el_ultimo_precio_de_cada_sucursal(base):
    """Un precio viejo más barato (Vea, 1000, de hace un mes) no es el "desde" de la sugerencia."""
    from canasta.optimizador.cargador import IndiceProductos
    from tests.test_consultas import _precio_viejo
    _precio_viejo(base)
    s = IndiceProductos.desde(base).sugerir("leche entera serenisima 1")
    assert s[0].codigo == "7790000000011" and s[0].desde == 1300
