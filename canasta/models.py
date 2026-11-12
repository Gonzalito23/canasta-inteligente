"""Estructuras livianas que viajan entre etapas (baratas de serializar con pickle)."""
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal


@dataclass(slots=True, frozen=True)
class Fuente:
    """De dónde sale la ingesta: un ZIP diario de SEPA en disco o un servidor (mock) con /indice."""
    tipo: Literal["archivo", "mock"]
    ubicacion: str           # ruta del ZIP o URL base del servidor

    @staticmethod
    def archivo(ruta) -> "Fuente":
        return Fuente("archivo", str(ruta))

    @staticmethod
    def mock(url: str) -> "Fuente":
        return Fuente("mock", url.rstrip("/"))


@dataclass(slots=True, frozen=True)
class Pedido:
    """Un archivo a descargar."""
    url: str
    fecha: str
    nombre: str


@dataclass(slots=True)
class Descarga:
    """ZIP de una empresa, listo para parsear.

    Trae los bytes (`datos`) si vino por red, o solo la referencia (`ruta` + `miembro`) si está
    dentro del ZIP diario en disco: así a los procesos se les manda una referencia liviana y no
    cientos de MB serializados (RNF-2.4).
    """
    fecha: str
    nombre: str
    datos: bytes | None = None
    ruta: str | None = None
    miembro: str | None = None


@dataclass(slots=True, frozen=True)
class Fallido:
    """Pedido que no se pudo descargar después de agotar los reintentos."""
    url: str
    motivo: str              # "timeout", "conexion", "http_503", ...
    intentos: int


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
    # Precio de referencia que calcula la cadena (p. ej. $/kg). Solo sirve para confirmar packs.
    precio_referencia: str = ""
    cantidad_referencia: str = ""
    unidad_referencia: str = ""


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


@dataclass(slots=True, frozen=True)
class ProductoMatching:
    """Lo que el matching necesita de un producto (RF-5.2). La descripción y la marca llegan como
    están en la base; `matching.preparar` las reemplaza por su versión normalizada."""
    codigo: str
    ean: str | None
    descripcion: str
    marca: str
    cantidad: float | None
    unidad: str | None
    empresas: frozenset[str]   # id_comercio de las cadenas que lo venden


@dataclass(slots=True, frozen=True)
class Vinculo:
    """Dos productos que superan el umbral de similitud (`codigo` < `otro`)."""
    codigo: str
    otro: str
    similitud: float


@dataclass(slots=True, frozen=True)
class Equivalencia:
    """Un producto y el grupo al que quedó unido: `grupo` es el código del representante."""
    codigo: str
    grupo: str
    similitud: float           # la del mejor vínculo con el que entró al grupo


@dataclass(slots=True, frozen=True)
class ItemLista:
    """Un renglón de la lista de compras: "2 x leche entera 1 l" -> ("leche entera 1 l", 2)."""
    texto: str
    cantidad: int = 1


@dataclass(slots=True, frozen=True)
class ItemResuelto:
    """Un ítem de la lista y el producto de la base que se eligió para él."""
    item: ItemLista
    codigo: str
    descripcion: str
    cantidad: float | None     # tamaño del producto, en unidad base
    unidad: str | None


@dataclass(slots=True, frozen=True)
class Sugerencia:
    """Un producto que se ofrece mientras se escribe la lista (la web), con lo que ayuda a elegir."""
    codigo: str
    descripcion: str
    cantidad: float | None
    unidad: str | None
    cadenas: int               # cadenas que lo venden (su grupo del matching entero)
    desde: float               # el precio efectivo más barato entre las sucursales


@dataclass(slots=True, frozen=True)
class Cercania:
    """Dónde está quien compra y con cuántas de sus sucursales más cercanas quiere comparar."""
    lat: float
    lon: float
    cantidad: int


@dataclass(slots=True, frozen=True)
class SucursalCercana:
    """Una sucursal y a cuántos km queda de quien compra."""
    comercio: Comercio
    distancia_km: float


class SinSucursalesCerca(ValueError):
    """No hay ninguna sucursal a la distancia máxima de la ubicación pedida. La web la distingue de
    otros errores para pedir que se marque la ubicación a mano."""


@dataclass(slots=True)
class Canasta:
    """Entrada del optimizador: liviana y sin conexión a la base, para poder mandarla a procesos.
    `precios[i][s]` es el precio efectivo del ítem i en la sucursal s (None si no lo vende);
    las sucursales están ordenadas por id."""
    items: list[ItemResuelto]
    sucursales: list[Comercio]
    precios: list[list[float | None]]
    no_encontrados: list[ItemLista]
    # El precio más caro de cada ítem en toda la zona, para la penalización (RF-8.3). Hace falta
    # cuando solo se compara en algunas sucursales: un ítem puede no estar en ninguna. Vacía = se
    # toma de `precios`.
    maximos: list[float] = field(default_factory=list)


@dataclass(slots=True, frozen=True)
class CompraItem:
    """Dónde se compra un ítem en una opción. Sin sucursal = faltante: el subtotal es la penalización."""
    item: ItemResuelto
    sucursal: str | None
    precio: float | None       # unitario
    subtotal: float            # cantidad x precio, o la penalización

    @property
    def precio_por_unidad(self) -> float | None:
        if self.precio is None or not self.item.cantidad:
            return None
        return self.precio / self.item.cantidad


@dataclass(slots=True, frozen=True)
class OpcionCompra:
    """Una forma de comprar la lista: en qué sucursales, el total y el detalle por ítem."""
    sucursales: tuple[str, ...]
    total: float               # incluye penalizaciones y costo fijo
    detalle: tuple[CompraItem, ...]

    @property
    def faltantes(self) -> int:
        return sum(c.sucursal is None for c in self.detalle)


@dataclass(slots=True)
class ResultadoOptimizacion:
    """La mejor opción, la mejor sucursal única (modo A) y contra qué se compara el ahorro (RF-8.6)."""
    mejor: OpcionCompra
    mejor_unica: OpcionCompra
    ranking: list[OpcionCompra]          # modo A: todas las sucursales, de la más barata a la más cara
    no_encontrados: list[ItemLista]
    sucursales: list[Comercio]           # las de la canasta, para mostrar nombres y direcciones
    cercanas: list["SucursalCercana"] = field(default_factory=list)   # vacía = se comparó en todas

    @property
    def promedio(self) -> float:
        return sum(o.total for o in self.ranking) / len(self.ranking)

    @property
    def mas_cara(self) -> float:
        return self.ranking[-1].total

    @property
    def ahorro_vs_unica(self) -> float:
        return self.mejor_unica.total - self.mejor.total

    @property
    def ahorro_vs_promedio(self) -> float:
        return self.promedio - self.mejor.total

    @property
    def ahorro_vs_mas_cara(self) -> float:
        return self.mas_cara - self.mejor.total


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
    fallidos: list[Fallido] = field(default_factory=list)
    interrumpido: bool = False

    def etapa(self, nombre: str) -> Counter:
        return self.etapas.setdefault(nombre, Counter())

    def sumar(self, otro: "Reporte") -> None:
        for nombre, c in otro.etapas.items():
            self.etapa(nombre).update(c)
        self.fallidos.extend(otro.fallidos)

    def cuadra(self, cadena: tuple[str, ...] = ()) -> bool:
        """Cada etapa cumple entradas = salidas + descartes, y en `cadena` lo que sale de
        una etapa es exactamente lo que entra a la siguiente."""
        balanceadas = all(c["entradas"] == c["salidas"] + total_descartes(c) for c in self.etapas.values())
        encadenadas = all(
            self.etapa(a)["salidas"] == self.etapa(b)["entradas"] for a, b in zip(cadena, cadena[1:])
        )
        return balanceadas and encadenadas


@dataclass(slots=True)
class ResultadoEmpresa:
    """Lo que devuelve un proceso al terminar una empresa: sus sucursales en zona,
    los lotes normalizados y sus contadores, listos para el escritor único."""
    comercios: list[Comercio]
    lotes: list[list[FilaNormalizada]]
    reporte: Reporte
