"""Etapa 2: ZIP de SEPA -> Comercio y lotes de FilaPrecio.

El ZIP diario contiene un ZIP por empresa (`AAAA-MM-DD/sepa_..._comercio-sepa-N_....zip`),
cada uno con comercio.csv, sucursales.csv y productos.csv separados por '|'.
Ver docs/sepa.md.
"""
import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from canasta.models import Comercio, FilaPrecio
from canasta.zona import Zona

SEP = "|"
_PIE = re.compile(r"\W*[uú]ltima actualizaci", re.IGNORECASE)   # "Última actualización: ..." y variantes


def iter_zips_internos(zip_path: Path) -> Iterator[tuple[str, str, bytes]]:
    """Recorre el ZIP diario y devuelve (fecha, nombre, bytes) de cada ZIP de empresa."""
    with zipfile.ZipFile(zip_path) as externo:
        for info in externo.infolist():
            if not info.filename.endswith(".zip"):
                continue
            fecha, _, nombre = info.filename.partition("/")
            yield fecha, nombre, externo.read(info)


def _leer_csv(zf: zipfile.ZipFile, nombre: str, contadores: Counter | None = None) -> Iterator[dict[str, str]]:
    """Lee un CSV de SEPA en streaming. Descarta el pie ('Última actualización...') y filas rotas."""
    with zf.open(nombre) as fh:
        texto = io.TextIOWrapper(fh, encoding="utf-8-sig", errors="replace", newline="")
        encabezado = texto.readline().rstrip("\r\n").split(SEP)
        n = len(encabezado)
        for linea in texto:
            campos = linea.rstrip("\r\n").split(SEP)
            if len(campos) != n:
                if contadores is not None and linea.strip(" \r\n\x00") and not _PIE.match(linea):
                    contadores["descartada_columnas"] += 1
                continue
            yield dict(zip(encabezado, campos))


def parsear_empresa(
    fecha: str, datos: bytes, zona: Zona | None, contadores: Counter
) -> tuple[list[Comercio], Iterator[FilaPrecio]]:
    """Devuelve las sucursales dentro de la zona (None = todas) y un iterador de filas de precio."""
    if not datos:
        contadores["zip_vacio"] += 1
        return [], iter(())
    zf = zipfile.ZipFile(io.BytesIO(datos))

    banderas = {
        (r["id_comercio"], r["id_bandera"]): r["comercio_bandera_nombre"].strip()
        for r in _leer_csv(zf, "comercio.csv")
    }

    comercios: list[Comercio] = []
    for r in _leer_csv(zf, "sucursales.csv"):
        lat, lon = _a_float(r["sucursales_latitud"]), _a_float(r["sucursales_longitud"])
        localidad = r["sucursales_localidad"].strip()
        if zona and not zona.contiene(lat, lon, localidad):
            continue
        comercios.append(Comercio(
            id=f'{r["id_comercio"]}-{r["id_bandera"]}-{r["id_sucursal"]}',
            cadena=banderas.get((r["id_comercio"], r["id_bandera"]), ""),
            nombre=r["sucursales_nombre"].strip(),
            direccion=f'{r["sucursales_calle"].strip()} {r["sucursales_numero"].strip()}'.strip(),
            localidad=localidad,
            provincia=r["sucursales_provincia"].strip(),
            lat=lat,
            lon=lon,
        ))
    ids_validos = {c.id for c in comercios}

    def filas() -> Iterator[FilaPrecio]:
        for r in _leer_csv(zf, "productos.csv", contadores):
            contadores["filas_leidas"] += 1
            comercio_id = f'{r["id_comercio"]}-{r["id_bandera"]}-{r["id_sucursal"]}'
            if comercio_id not in ids_validos:
                contadores["fuera_de_zona"] += 1
                continue
            yield FilaPrecio(
                comercio_id=comercio_id,
                id_comercio=r["id_comercio"],
                id_producto=r["id_producto"].strip(),
                es_ean=r["productos_ean"].strip() == "1",
                descripcion=r["productos_descripcion"].strip(),
                marca=r["productos_marca"].strip(),
                cantidad_presentacion=r["productos_cantidad_presentacion"],
                unidad_presentacion=r["productos_unidad_medida_presentacion"],
                precio_lista=r["productos_precio_lista"],
                precio_promo=r["productos_precio_unitario_promo1"],
                fecha=fecha,
            )

    return comercios, filas()


def en_lotes(filas: Iterator[FilaPrecio], tam: int) -> Iterator[list[FilaPrecio]]:
    lote: list[FilaPrecio] = []
    for f in filas:
        lote.append(f)
        if len(lote) >= tam:
            yield lote
            lote = []
    if lote:
        yield lote


def _a_float(s: str) -> float | None:
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None
