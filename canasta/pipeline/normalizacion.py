"""Etapa 3a: llevar cada fila a una unidad base ('kg', 'l', 'un') y a números.

Funciones a nivel de módulo y sin estado: deben ser picklables para ProcessPoolExecutor.
"""
import re
from collections import Counter

from canasta.models import FilaNormalizada, FilaPrecio, contador_etapa

# alias (en minúscula, sin puntos ni espacios) -> (unidad base, factor)
_ALIAS: dict[str, tuple[str, float]] = {}
for _alias, _destino in [
    (("kg", "kgm", "kgr", "kgs", "kilo", "kilos", "kilogramo", "kilogramos"), ("kg", 1.0)),
    (("g", "gr", "grs", "grm", "gramo", "gramos"), ("kg", 0.001)),
    (("l", "lt", "lts", "ltr", "litro", "litros"), ("l", 1.0)),
    (("ml", "cc", "cm3", "cmq", "mililitro", "mililitros"), ("l", 0.001)),
    (("u", "un", "uni", "unid", "unidad", "unidades", "ud", "ea", "cu", "cj"), ("un", 1.0)),
]:
    for a in _alias:
        _ALIAS[a] = _destino

# "X 500 GRS", "1.5L", "x500g", "2,25 LTS", "BOT-1000-ml." (formato Cencosud)
_RE_CANTIDAD = re.compile(
    r"(\d+(?:[.,]\d+)?)[\s-]*(kgs?|kgr|kilos?|grs?|grm|gr|g|lts?|ltr|litros?|l|ml|cc|cm3)\.?(?![a-z])",
    re.IGNORECASE,
)


def unidad_base(texto: str) -> tuple[str, float] | None:
    """'Kg ' -> ('kg', 1); 'gr.' -> ('kg', 0.001); 'Precio x 100 Gr' -> ('kg', 0.001)."""
    s = re.sub(r"[^a-z0-9]", "", texto.lower())
    if s in _ALIAS:
        return _ALIAS[s]
    m = re.fullmatch(r"preciox\d*([a-z0-9]+)", s)
    return _ALIAS.get(m.group(1)) if m else None


def extraer_presentacion(f: FilaPrecio) -> tuple[float | None, str | None]:
    """Cantidad en unidad base.

    Prioriza el tamaño escrito en la descripción: hay cadenas que informan mal los campos numéricos
    (Cencosud manda '1.00 | ml.' para una botella de 1 L). Si la descripción no dice nada, usa los campos.
    """
    coincidencias = _RE_CANTIDAD.findall(f.descripcion)
    if coincidencias:
        numero, u = coincidencias[-1]
        base, factor = _ALIAS[u.lower()]
        valor = float(numero.replace(",", "."))
        if valor > 0:
            return valor * factor, base

    cantidad = _a_float(f.cantidad_presentacion)
    unidad = unidad_base(f.unidad_presentacion)
    if unidad and cantidad:
        return cantidad * unidad[1], unidad[0]
    if unidad:  # unidad sin cantidad
        return 1.0, unidad[0]
    return None, None


def codigo_producto(f: FilaPrecio) -> tuple[str, str | None]:
    """(codigo, ean). El EAN solo vale si SEPA lo marca como tal y no es todo ceros."""
    if f.es_ean and f.id_producto.strip("0"):
        return f.id_producto, f.id_producto
    return f"{f.id_comercio}:{f.id_producto}", None


def normalizar_fila(f: FilaPrecio) -> FilaNormalizada | str:
    """Devuelve la fila normalizada o el motivo de descarte."""
    precio = _a_float(f.precio_lista)
    if not precio or precio <= 0:
        return "precio_invalido"
    promo = _a_float(f.precio_promo)
    if promo is not None and not (0 < promo < precio):
        promo = None
    codigo, ean = codigo_producto(f)
    cantidad, unidad = extraer_presentacion(f)
    return FilaNormalizada(
        comercio_id=f.comercio_id, codigo=codigo, ean=ean,
        descripcion=f.descripcion, marca=f.marca,
        cantidad=cantidad, unidad=unidad,
        precio_lista=precio, precio_promo=promo, fecha=f.fecha,
    )


def normalizar_lote(lote: list[FilaPrecio]) -> tuple[list[FilaNormalizada], Counter]:
    """Unidad de trabajo para el pool de procesos: un lote entra; salen las filas normalizadas
    y el contador de la etapa (entradas, salidas, descarte_<motivo>)."""
    salida: list[FilaNormalizada] = []
    contador = contador_etapa(entradas=len(lote))
    for f in lote:
        r = normalizar_fila(f)
        if isinstance(r, str):
            contador[f"descarte_{r}"] += 1
        else:
            salida.append(r)
    contador["salidas"] = len(salida)
    return salida, contador


def _a_float(s: str) -> float | None:
    try:
        return float(s.strip().replace(",", "."))
    except (ValueError, AttributeError):
        return None
