import pytest

from canasta.zona import Zona, distancia_km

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
