"""Filtro geográfico de sucursales: radio alrededor de un centro, con respaldo por localidad, y las
sucursales más cercanas a quien compra."""
import math
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from canasta.config import CENTRO, DISTANCIA_MAXIMA_KM, LOCALIDADES, RADIO_KM
from canasta.models import Comercio, SucursalCercana

_RADIO_TIERRA_KM = 6371.0


def distancia_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia de haversine."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _RADIO_TIERRA_KM * math.asin(math.sqrt(a))


def _con_coordenadas(lat: float | None, lon: float | None) -> bool:
    """(0, 0) es como vienen las coordenadas vacías en algunas cadenas."""
    return lat is not None and lon is not None and (lat, lon) != (0.0, 0.0)


def mas_cercanas(sucursales: Iterable[Comercio], lat: float, lon: float, cantidad: int,
                 maximo_km: float = DISTANCIA_MAXIMA_KM) -> list[SucursalCercana]:
    """Las `cantidad` sucursales más cercanas a (lat, lon), a `maximo_km` o menos, de la más cercana
    a la más lejana (a igual distancia, por id). Las que no tienen coordenadas no cuentan."""
    if cantidad < 1:
        raise ValueError("La cantidad de sucursales cercanas tiene que ser al menos 1.")
    cerca = [SucursalCercana(s, distancia_km(lat, lon, s.lat, s.lon)) for s in sucursales if _con_coordenadas(s.lat, s.lon)]
    cerca = [s for s in cerca if s.distancia_km <= maximo_km]
    return sorted(cerca, key=lambda s: (s.distancia_km, s.comercio.id))[:cantidad]


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


@dataclass(frozen=True)
class Zona:
    centro: tuple[float, float] = CENTRO
    radio_km: float = RADIO_KM
    localidades: tuple[str, ...] = LOCALIDADES

    def contiene(self, lat: float | None, lon: float | None, localidad: str) -> bool:
        # Las coordenadas mandan: la localidad viene mal cargada en algunas cadenas (DIA pone "BUENOS AIRES").
        if _con_coordenadas(lat, lon):
            return distancia_km(lat, lon, *self.centro) <= self.radio_km
        loc = _sin_tildes(localidad)
        return any(l in loc for l in self.localidades)
