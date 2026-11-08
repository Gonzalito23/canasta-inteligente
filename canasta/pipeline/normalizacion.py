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
    (("ml", "cc", "cm3", "cmq", "mililitro", "mililitros", "mi"), ("l", 0.001)),   # "mi": errata de Cencosud
    (("dm3",), ("l", 1.0)),
    (("u", "un", "uni", "unid", "unidad", "unidades", "ud", "ea", "cu", "cj"), ("un", 1.0)),
]:
    for a in _alias:
        _ALIAS[a] = _destino

# Pack opcional delante del tamaño: "20X2GR", "6 X 1.5 L" (RF-4.3). Solo cuenta si al segundo número
# lo sigue una unidad ("50X60", las medidas de un paño, no es un pack), si el primero está suelto
# ("TOTAL12 X500CC") y si tiene hasta dos cifras ("VERMUT 746 X 750 CC"). Aun así, el texto no
# alcanza: "LATITUD 33 X 750 CC" es una botella. El total se usa solo si otra fuente lo confirma.
_PACK = r"(?:(?<![a-z\d.,])(\d{1,2})\s*x\s*)?"
_TOLERANCIA = 0.1   # diferencia relativa admitida al confirmar un pack
# "X 500 GRS", "1.5L", "x500g", "2,25 LTS", "BOT-1000-ml." (formato Cencosud; a veces "-mi" por "-ml")
_RE_CANTIDAD = re.compile(
    _PACK + r"(\d+(?:[.,]\d+)?)[\s-]*(kgs?|kgr|kilos?|grs?|grm|gr|g|lts?|ltr|litros?|l|ml|cc|cm3|dm3|mi(?=\.?\s*$))"
    r"\.?(?![a-z])",
    re.IGNORECASE,
)
# "X 30 UNI", "PAQ 100 UNI": cantidad de unidades escrita solo en la descripción.
_RE_UNIDADES = re.compile(
    r"(?<![a-z\d.,])" + _PACK + r"(\d+)\s*(unidades|unidad|unid|uni|un)\.?(?![a-z])",
    re.IGNORECASE,
)


def _de_descripcion(patron: re.Pattern, descripcion: str,
                    confirmaciones: list[tuple[float, str]]) -> tuple[float, str] | None:
    """Tamaño que `patron` encuentra en la descripción (el último). Si es un pack, el total se usa
    solo si coincide con alguna de las `confirmaciones`; si no, el tamaño de una unidad."""
    coincidencias = patron.findall(descripcion)
    if not coincidencias:
        return None
    pack, numero, u = coincidencias[-1]
    base, factor = _ALIAS[u.lower()]
    sencillo = float(numero.replace(",", ".")) * factor
    if sencillo <= 0:
        return None
    if pack and int(pack) > 1:
        total = sencillo * int(pack)
        if any(b == base and abs(total - q) <= _TOLERANCIA * q for q, b in confirmaciones):
            return total, base
    return sencillo, base


def tamano_en_texto(texto: str) -> tuple[float, str] | None:
    """Tamaño escrito en un texto libre ("leche entera 1 l" -> (1.0, 'l')), sin confirmar packs."""
    return _de_descripcion(_RE_CANTIDAD, texto, []) or _de_descripcion(_RE_UNIDADES, texto, [])


def quitar_tamano(texto: str) -> str:
    """El texto sin los tamaños que reconoce `tamano_en_texto`."""
    return _RE_UNIDADES.sub(" ", _RE_CANTIDAD.sub(" ", texto))


def cantidades_de_referencia(f: FilaPrecio) -> list[tuple[float, str]]:
    """Cantidades que implica el precio de referencia de la cadena: precio de lista / precio de
    referencia. Las cadenas lo informan de dos formas, así que se devuelven las dos lecturas:
    por kg, l o unidad (Carrefour: "$18.833 | 300 GRM") o por la cantidad de referencia
    (otras: "$5.570 | 1000 GR")."""
    lista, referencia = _a_float(f.precio_lista), _a_float(f.precio_referencia)
    unidad = unidad_base(f.unidad_referencia)
    if not (lista and referencia and referencia > 0 and unidad):
        return []
    base, factor = unidad
    veces = lista / referencia
    cantidades = [(veces, base)]
    if (cantidad := _a_float(f.cantidad_referencia)) and cantidad > 0:
        cantidades.append((veces * cantidad * factor, base))
    return cantidades


def unidad_base(texto: str) -> tuple[str, float] | None:
    """'Kg ' -> ('kg', 1); 'gr.' -> ('kg', 0.001); 'Precio x 100 Gr' -> ('kg', 0.001)."""
    s = re.sub(r"[^a-z0-9]", "", texto.lower())
    if s in _ALIAS:
        return _ALIAS[s]
    m = re.fullmatch(r"preciox\d*([a-z0-9]+)", s)
    return _ALIAS.get(m.group(1)) if m else None


def extraer_presentacion(f: FilaPrecio) -> tuple[float | None, str | None]:
    """Cantidad en unidad base, en este orden:

    1. Peso o volumen escrito en la descripción: hay cadenas que informan mal los campos numéricos
       (Cencosud manda '1.00 | ml.' para una botella de 1 L).
    2. Peso o volumen de los campos numéricos.
    3. Cantidad de unidades de la descripción ("X 30 UNI"): muchas cadenas mandan '1 UNI' en los campos.
    4. Unidades de los campos.

    Los packs de la descripción se confirman con los campos o con el precio de referencia.
    """
    campos = None
    if (unidad := unidad_base(f.unidad_presentacion)) is not None:
        cantidad = _a_float(f.cantidad_presentacion) or 1.0   # unidad sin cantidad: 1
        campos = cantidad * unidad[1], unidad[0]
    confirmaciones = cantidades_de_referencia(f) + ([campos] if campos else [])
    if (desc := _de_descripcion(_RE_CANTIDAD, f.descripcion, confirmaciones)) is not None:
        return desc
    if campos is not None and campos[1] != "un":
        return campos
    if (desc := _de_descripcion(_RE_UNIDADES, f.descripcion, confirmaciones)) is not None:
        return desc
    return campos or (None, None)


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
