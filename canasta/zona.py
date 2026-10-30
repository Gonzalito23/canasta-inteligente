"""Filtro geográfico de sucursales: radio alrededor de un centro, con respaldo por localidad."""
import math
import unicodedata
from dataclasses import dataclass

from canasta.config import CENTRO, LOCALIDADES, RADIO_KM

_RADIO_TIERRA_KM = 6371.0


def distancia_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia de haversine."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _RADIO_TIERRA_KM * math.asin(math.sqrt(a))


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


@dataclass(frozen=True)
class Zona:
    centro: tuple[float, float] = CENTRO
    radio_km: float = RADIO_KM
    localidades: tuple[str, ...] = LOCALIDADES

    def contiene(self, lat: float | None, lon: float | None, localidad: str) -> bool:
        # Las coordenadas mandan: la localidad viene mal cargada en algunas cadenas (DIA pone "BUENOS AIRES").
        if lat is not None and lon is not None and (lat, lon) != (0.0, 0.0):
            return distancia_km(lat, lon, *self.centro) <= self.radio_km
        loc = _sin_tildes(localidad)
        return any(l in loc for l in self.localidades)
