"""Estructuras livianas que viajan entre etapas (baratas de serializar con pickle)."""
from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class Comercio:
    id: str                  # "{id_comercio}-{id_bandera}-{id_sucursal}"
    cadena: str
    nombre: str
    direccion: str = ""
    localidad: str = ""
    provincia: str = ""
    lat: float | None = None
    lon: float | None = None


@dataclass(slots=True)
class FilaPrecio:
    """Fila cruda tal como sale del parser (todavía sin normalizar)."""
    comercio_id: str
    id_comercio: str
    id_producto: str
    es_ean: bool
    descripcion: str
    marca: str
    cantidad_presentacion: str
    unidad_presentacion: str
    precio_lista: str
    precio_promo: str
    fecha: str               # ISO, AAAA-MM-DD


@dataclass(slots=True)
class FilaNormalizada:
    comercio_id: str
    codigo: str
    ean: str | None
    descripcion: str
    marca: str
    cantidad: float | None   # en unidad base
    unidad: str | None       # "kg", "l", "un"
    precio_lista: float
    precio_promo: float | None
    fecha: str

    @property
    def precio_por_unidad(self) -> float | None:
        if not self.cantidad:
            return None
        return (self.precio_promo or self.precio_lista) / self.cantidad


# Centinela de fin de stream entre etapas.
FIN = None
