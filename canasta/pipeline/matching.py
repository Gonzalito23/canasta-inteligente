"""Etapa 3b: unificar productos entre cadenas: EAN exacto y respaldo por similitud (rapidfuzz).

1. EAN (RF-5.1): un código de barras real ya es un único producto en la base (`producto.codigo`),
   lo venda la cadena que lo venda. No hace falta compararlo.
2. Similitud (RF-5.2): cada producto sin EAN se compara con los demás productos del mismo tamaño
   (bloque `unidad` + `cantidad`) que venden otras cadenas y tienen una marca compatible (y, si
   un producto escribe su marca en la descripción, la del otro también la nombra). La
   similitud es `token_sort_ratio` de rapidfuzz sobre la descripción normalizada; se aceptan los
   pares que llegan al umbral.
3. Grupos: los pares se unen de mayor a menor similitud, sin juntar nunca dos productos de la misma
   cadena (dos códigos de una cadena son dos productos distintos) ni dos EAN distintos.

`vincular_lote` es la unidad de trabajo que se reparte entre procesos (RF-5.3): recibe un chunk de
productos sin EAN y solo los candidatos de sus bloques, así cada tarea viaja liviana (RNF-2.4).
"""
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import replace

from rapidfuzz import fuzz, process

from canasta.models import Equivalencia, ProductoMatching, Vinculo, contador_etapa
from canasta.pipeline.normalizacion import quitar_tamano

# Palabras que no distinguen productos: unidades sueltas, artículos y los códigos de envase de
# Cencosud ("PAQ-1-Kg", "SOB-1-Kg", "HMA-1-Kg"). Los números sueltos tampoco: suelen ser códigos
# internos ("PATEGRAS HORMA LS 18394").
_RELLENO = frozenset(
    "x xkg xkgm kg kgm kgs kgr gr grs grm g cc ml l lt lts ltr un uni unid u "
    "de del la el los las con y en al a c s d p "
    "paq pza cjn bot bli tub env vac sch bsa bol sob hma bja lat "
    "elab elaboracion propia trozado trozada".split()   # pan del día y piezas cortadas: no es otro producto
)
_ABREVIATURAS = {"sl": "sin lactosa"}
_MARCAS_GENERICAS = frozenset({"s d", "sd", "s m", "sin marca", "generico", "generica", "varios", "sin especificar"})
# Marcas propias de las cadenas de la zona. Cuando la descripción no las nombra son la etiqueta de la
# carnicería, la verdulería o la panadería de la cadena ("CARREFOUR EL MERCADO"), no la de un fabricante.
_CADENAS = frozenset({"coto", "carrefour", "dia", "toledo", "disco", "vea", "jumbo", "cooperativa", "market"})
_UMBRAL_MARCA = 80   # dos marcas escritas distinto ("LA SEREN?SIM", "LA SERENISIMA") siguen siendo la misma


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def normalizar_texto(descripcion: str) -> str:
    """Descripción comparable: minúsculas, sin tildes, sin tamaños ni palabras de relleno."""
    d = _sin_tildes(descripcion).lower()
    d = quitar_tamano(d)     # el tamaño se compara aparte
    palabras = re.sub(r"[^a-z0-9]+", " ", d).split()
    return " ".join(_ABREVIATURAS.get(p, p) for p in palabras if p not in _RELLENO and not p.isdigit())


def _normalizar_marca(marca: str) -> str:
    m = " ".join(re.sub(r"[^a-z0-9]+", " ", _sin_tildes(marca).lower()).split())
    return "" if m in _MARCAS_GENERICAS else m


def preparar(p: ProductoMatching) -> ProductoMatching:
    """El mismo producto con la descripción y la marca normalizadas. La marca propia de una cadena
    que la descripción no nombra cuenta como genérica (`_CADENAS`)."""
    descripcion, marca = normalizar_texto(p.descripcion), _normalizar_marca(p.marca)
    if marca.split()[:1] and marca.split()[0] in _CADENAS and not _escrita(marca, descripcion):
        marca = ""
    return replace(p, descripcion=descripcion, marca=marca)


def marcas_compatibles(a: str, b: str) -> bool:
    """Marcas ya normalizadas. Una vacía o genérica no decide; si no, deben parecerse o una
    contener a la otra (algunas cadenas recortan el nombre: "CARREFOUR ETIQUETA N")."""
    return not a or not b or a in b or b in a or fuzz.ratio(a, b) >= _UMBRAL_MARCA


def _escrita(marca: str, descripcion: str) -> str:
    """La marca (sin palabras de relleno), si la descripción la nombra entera; si no, vacío."""
    palabras = [w for w in marca.split() if w not in _RELLENO and not w.isdigit()]
    texto = set(descripcion.split())
    return " ".join(palabras) if palabras and all(w in texto for w in palabras) else ""


def _marca_escrita(p: ProductoMatching) -> str:
    """La marca, si el producto la tiene escrita en su propia descripción ("GRANOLA COTO")."""
    return _escrita(p.marca, p.descripcion)


def _marca_presente(p: ProductoMatching, otro: ProductoMatching) -> bool:
    """Si `p` escribe su marca en la descripción, la del otro también tiene que nombrarla, aunque
    sea con algún error ("LA SEREN SIMA"). Evita "GRANOLA COTO" = "Granola de coco": la similitud
    del texto es alta, pero "coto" es una marca y "coco" un ingrediente."""
    marca = _marca_escrita(p)
    return not marca or fuzz.partial_ratio(marca, otro.descripcion) >= _UMBRAL_MARCA


def _bloque(p: ProductoMatching) -> tuple[str, float] | None:
    """Solo se comparan productos del mismo tamaño; sin tamaño no se compara."""
    if p.unidad is None or not p.cantidad:
        return None
    return p.unidad, round(p.cantidad, 3)


def crear_tareas(
    productos: list[ProductoMatching], tam_chunk: int
) -> list[tuple[list[ProductoMatching], list[ProductoMatching]]]:
    """Reparte los productos sin EAN en chunks de `tam_chunk`. Cada chunk va con los candidatos de
    sus bloques. El orden es fijo (bloque y código), así las tareas son siempre las mismas."""
    bloques: dict[tuple, list[ProductoMatching]] = defaultdict(list)
    for p in productos:
        if (b := _bloque(p)) is not None:
            bloques[b].append(p)
    consultas = sorted((p for p in productos if p.ean is None and _bloque(p) is not None),
                       key=lambda p: (_bloque(p), p.codigo))
    tareas = []
    for i in range(0, len(consultas), tam_chunk):
        lote = consultas[i:i + tam_chunk]
        claves = dict.fromkeys(_bloque(p) for p in lote)
        tareas.append((lote, [c for k in claves for c in bloques[k]]))
    return tareas


def vincular_lote(lote: list[ProductoMatching], candidatos: list[ProductoMatching], umbral: float) -> list[Vinculo]:
    """Unidad de trabajo del matching (RNF-1.3): los pares de `lote` × `candidatos` que llegan al
    umbral, son de cadenas distintas y tienen marcas compatibles. Corre en un proceso del pool."""
    bloques: dict[tuple, tuple[list, list]] = defaultdict(lambda: ([], []))
    for c in candidatos:
        productos, textos = bloques[_bloque(c)]
        productos.append(c)
        textos.append(c.descripcion)
    vinculos = []
    for p in lote:
        productos, textos = bloques.get(_bloque(p), ([], []))
        for _, similitud, i in process.extract(p.descripcion, textos, scorer=fuzz.token_sort_ratio,
                                               score_cutoff=umbral, limit=None):
            c = productos[i]
            # Un par entre dos productos sin EAN aparece desde los dos lados: se anota una sola vez.
            if c.codigo == p.codigo or (c.ean is None and c.codigo < p.codigo):
                continue
            if p.empresas & c.empresas or not marcas_compatibles(p.marca, c.marca):
                continue
            if not (_marca_presente(p, c) and _marca_presente(c, p)):
                continue
            vinculos.append(Vinculo(*sorted((p.codigo, c.codigo)), round(similitud, 1)))
    return vinculos


def agrupar(productos: list[ProductoMatching], vinculos: list[Vinculo]) -> list[Equivalencia]:
    """Une los pares de mayor a menor similitud (y por código ante empates, para ser determinista).
    Un par se descarta si juntaría dos productos de la misma cadena o dos EAN distintos."""
    por_codigo = {p.codigo: p for p in productos}
    padre: dict[str, str] = {}
    empresas = {c: set(p.empresas) for c, p in por_codigo.items()}
    ean = {c: p.ean for c, p in por_codigo.items()}
    similitud: dict[str, float] = {}

    def raiz(c: str) -> str:
        while padre.get(c, c) != c:
            c = padre[c]
        return c

    for v in sorted(set(vinculos), key=lambda v: (-v.similitud, v.codigo, v.otro)):
        a, b = raiz(v.codigo), raiz(v.otro)
        if a == b or empresas[a] & empresas[b] or (ean[a] and ean[b]):
            continue
        padre[b] = a
        empresas[a] |= empresas.pop(b)
        ean[a] = ean[a] or ean[b]
        for c in (v.codigo, v.otro):
            similitud.setdefault(c, v.similitud)   # el primero aceptado es el de mayor similitud

    grupos: dict[str, list[str]] = defaultdict(list)
    for c in similitud:
        grupos[raiz(c)].append(c)
    equivalencias = []
    for raiz_grupo, miembros in grupos.items():
        representante = ean[raiz_grupo] or min(miembros)
        equivalencias += [Equivalencia(c, representante, similitud[c]) for c in miembros]
    return sorted(equivalencias, key=lambda e: e.codigo)


def contar(productos: list[ProductoMatching], equivalencias: list[Equivalencia]) -> Counter:
    """Contador de la etapa "matching": entran los productos sin EAN; salen los que quedaron en un
    grupo. El resto no se pierde: sigue en la base, solo que sin vincular."""
    vinculados = {e.codigo for e in equivalencias}
    sin_ean = [p for p in productos if p.ean is None]
    sin_tamano = sum(_bloque(p) is None for p in sin_ean)
    salidas = sum(p.codigo in vinculados for p in sin_ean)
    return contador_etapa(entradas=len(sin_ean), salidas=salidas, sin_tamano=sin_tamano,
                          sin_coincidencia=len(sin_ean) - salidas - sin_tamano)
