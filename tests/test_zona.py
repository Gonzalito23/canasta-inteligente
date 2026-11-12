import pytest

from canasta.models import Comercio
from canasta.zona import Zona, distancia_km, mas_cercanas

MDP = Zona()


def test_distancia_conocida():
    # Mar del Plata -> Miramar, unos 37 km en línea recta
    assert distancia_km(-38.0055, -57.5426, -38.2422, -57.7948) == pytest.approx(34, abs=4)


@pytest.mark.parametrize("lat, lon, localidad, dentro", [
    (-38.0016, -57.5502, "MAR DEL PLATA", True),        # centro
    (-38.0419852, -57.5476181, "BUENOS AIRES", True),    # DIA: localidad mal cargada
    (-38.009, -57.709, "Batán", True),
    (-38.07935, -57.58334, "Mar del Plata", True),       # Coto, sur de la ciudad
    (-38.2422279, -57.7947644, "Miramar", False),
    (-34.61, -58.43, "Mar del Plata", False),            # coordenadas mandan sobre el texto
    (None, None, "Batán", True),                          # sin coordenadas: respaldo por texto
    (None, None, "MAR DEL PLATA", True),
    (0.0, 0.0, "Mar del Plata", True),                    # (0,0) = coordenada vacía
    (None, None, "Miramar", False),
])
def test_contiene(lat, lon, localidad, dentro):
    assert MDP.contiene(lat, lon, localidad) is dentro


SUC = [Comercio("a", "Vea", "Centro", lat=-38.0016, lon=-57.5502),
       Comercio("b", "Carrefour", "Constitución", lat=-37.9539, lon=-57.5792),
       Comercio("c", "Coto", "Juan B. Justo", lat=-38.0794, lon=-57.5833),
       Comercio("d", "DIA", "Sin coordenadas"),
       Comercio("e", "DIA", "Coordenada vacía", lat=0.0, lon=0.0)]


def test_mas_cercanas_ordena_por_distancia():
    r = mas_cercanas(SUC, -38.0, -57.55, 2)
    assert [s.comercio.id for s in r] == ["a", "b"]
    assert r[0].distancia_km < 0.5 and 5 < r[1].distancia_km < 7


def test_mas_cercanas_pide_mas_de_las_que_hay():
    # "d" y "e" no tienen coordenadas válidas
    assert [s.comercio.id for s in mas_cercanas(SUC, -38.0, -57.55, 50)] == ["a", "b", "c"]


def test_mas_cercanas_empate_por_id():
    gemelas = [Comercio("z", "X", "1", lat=-38.0, lon=-57.5), Comercio("y", "X", "2", lat=-38.0, lon=-57.5)]
    assert [s.comercio.id for s in mas_cercanas(gemelas, -38.0, -57.5, 2)] == ["y", "z"]


def test_mas_cercanas_solo_hasta_la_distancia_maxima():
    # Desde Miramar: Coto queda a unos 26 km, el resto más lejos
    assert mas_cercanas(SUC, -38.2422, -57.7948, 5, maximo_km=20) == []
    assert [s.comercio.id for s in mas_cercanas(SUC, -38.2422, -57.7948, 5, maximo_km=30)] == ["c"]


def test_mas_cercanas_cantidad_invalida():
    with pytest.raises(ValueError, match="al menos 1"):
        mas_cercanas(SUC, -38.0, -57.55, 0)
