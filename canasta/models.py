"""Estructuras livianas que viajan entre etapas (baratas de serializar con pickle)."""
from collections import Counter
from dataclasses import dataclass, field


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


def contador_etapa(entradas: int = 0, salidas: int = 0, **descartes: int) -> Counter:
    """Contador con el formato común a todas las etapas: entradas, salidas y descarte_<motivo>."""
    c = Counter(entradas=entradas, salidas=salidas)
    c.update({f"descarte_{motivo}": n for motivo, n in descartes.items() if n})
    return c


def total_descartes(c: Counter) -> int:
    return sum(v for k, v in c.items() if k.startswith("descarte_"))


@dataclass
class Reporte:
    """Contadores de una ejecución, uno por etapa, en el orden en que se recorren.

    Cada worker puede llevar su propio Reporte y unirlo al final con `sumar`.
    """
    etapas: dict[str, Counter] = field(default_factory=dict)
    segundos: float = 0.0

    def etapa(self, nombre: str) -> Counter:
        return self.etapas.setdefault(nombre, Counter())

    def sumar(self, otro: "Reporte") -> None:
        for nombre, c in otro.etapas.items():
            self.etapa(nombre).update(c)

    def cuadra(self, cadena: tuple[str, ...] = ()) -> bool:
        """Cada etapa cumple entradas = salidas + descartes, y en `cadena` lo que sale de
        una etapa es exactamente lo que entra a la siguiente."""
        balanceadas = all(c["entradas"] == c["salidas"] + total_descartes(c) for c in self.etapas.values())
        encadenadas = all(
            self.etapa(a)["salidas"] == self.etapa(b)["entradas"] for a, b in zip(cadena, cadena[1:])
        )
        return balanceadas and encadenadas
