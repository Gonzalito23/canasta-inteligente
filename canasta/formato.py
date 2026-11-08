"""Formato de salida compartido por la CLI y la web, para que muestren lo mismo (RNF-1.6, RNF-8.1)."""
from canasta.models import Comercio


def pesos(x: float) -> str:
    """Importe en formato argentino: 1234.5 -> "$1.234,50"."""
    return "$" + f"{x:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def nombre_sucursal(comercio: Comercio) -> str:
    """"Hipermercado Carrefour Mar del Plata"; sin repetir la cadena si ya está en el nombre."""
    if comercio.cadena.lower() in comercio.nombre.lower():
        return comercio.nombre
    return f"{comercio.cadena} {comercio.nombre}"


def presentacion(cantidad: float | None, unidad: str | None) -> str:
    """El tamaño de forma amigable: "500 g" en vez de "0,5 kg", "750 ml" en vez de "0,75 l"."""
    if not cantidad or not unidad:
        return ""
    if unidad == "kg" and cantidad < 1:
        return f"{cantidad * 1000:g} g"
    if unidad == "l" and cantidad < 1:
        return f"{cantidad * 1000:g} ml"
    return f"{cantidad:g} {unidad}"


def direccion(comercio: Comercio) -> str:
    """"Av. Constitución 7598, Mar del Plata" (vacío si la sucursal no la informa)."""
    return ", ".join(x for x in (comercio.direccion, comercio.localidad) if x)
