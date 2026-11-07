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

from canasta.models import Comercio, Descarga, FilaPrecio, Reporte
from canasta.zona import Zona

SEP = "|"
_PIE = re.compile(r"\W*[uú]ltima actualizaci", re.IGNORECASE)   # "Última actualización: ..." y variantes


def listar_archivo(zip_path: Path | str) -> list[Descarga]:
    """Una Descarga por cada ZIP de empresa del ZIP diario. Solo referencias: no lee los datos."""
    with zipfile.ZipFile(zip_path) as externo:
        descargas = []
        for info in externo.infolist():
            if not info.filename.endswith(".zip"):
                continue
            fecha, _, nombre = info.filename.partition("/")
            descargas.append(Descarga(fecha, nombre, ruta=str(zip_path), miembro=info.filename))
        return descargas


def leer_datos(descarga: Descarga) -> bytes:
    """Bytes del ZIP de la empresa: los que vinieron por red o los que están en el ZIP diario."""
    if descarga.datos is not None:
        return descarga.datos
    with zipfile.ZipFile(descarga.ruta) as externo:
        return externo.read(descarga.miembro)


def _leer_csv(zf: zipfile.ZipFile, nombre: str, contador: Counter | None = None) -> Iterator[dict[str, str]]:
    """Lee un CSV de SEPA en streaming. Las líneas vacías y el pie ('Última actualización...') no son datos.

    Con `contador`, cada línea de datos suma una entrada y las filas rotas se descartan con motivo
    `columnas`; las filas válidas las cuenta el que las consume (salida u otro descarte).
    """
    with zf.open(nombre) as fh:
        texto = io.TextIOWrapper(fh, encoding="utf-8-sig", errors="replace", newline="")
        encabezado = texto.readline().rstrip("\r\n").split(SEP)
        n = len(encabezado)
        for linea in texto:
            if not linea.strip(" \r\n\x00") or _PIE.match(linea):
                continue
            if contador is not None:
                contador["entradas"] += 1
            campos = linea.rstrip("\r\n").split(SEP)
            if len(campos) != n:
                if contador is not None:
                    contador["descarte_columnas"] += 1
                continue
            yield dict(zip(encabezado, campos))


def parsear_empresa(
    fecha: str, datos: bytes, zona: Zona | None, reporte: Reporte
) -> tuple[list[Comercio], Iterator[FilaPrecio]]:
    """Devuelve las sucursales dentro de la zona (None = todas) y un iterador de filas de precio.

    Cuenta en `reporte` las etapas "archivos" (un ZIP de empresa), "sucursales" y "lectura"
    (filas de productos). Si la empresa no tiene sucursales en la zona, no lee sus productos (RF-3.4).
    """
    archivos = reporte.etapa("archivos")
    archivos["entradas"] += 1
    if not datos:
        archivos["descarte_vacio"] += 1
        return [], iter(())
    zf = zipfile.ZipFile(io.BytesIO(datos))

    banderas = {
        (r["id_comercio"], r["id_bandera"]): r["comercio_bandera_nombre"].strip()
        for r in _leer_csv(zf, "comercio.csv")
    }

    sucursales = reporte.etapa("sucursales")
    comercios: list[Comercio] = []
    for r in _leer_csv(zf, "sucursales.csv", sucursales):
        lat, lon = _a_float(r["sucursales_latitud"]), _a_float(r["sucursales_longitud"])
        localidad = r["sucursales_localidad"].strip()
        if zona and not zona.contiene(lat, lon, localidad):
            sucursales["descarte_fuera_de_zona"] += 1
            continue
        sucursales["salidas"] += 1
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
    if not comercios:
        archivos["descarte_sin_sucursales_en_zona"] += 1
        return [], iter(())
    archivos["salidas"] += 1
    lectura = reporte.etapa("lectura")

    def filas() -> Iterator[FilaPrecio]:
        for r in _leer_csv(zf, "productos.csv", lectura):
            comercio_id = f'{r["id_comercio"]}-{r["id_bandera"]}-{r["id_sucursal"]}'
            if comercio_id not in ids_validos:
                lectura["descarte_fuera_de_zona"] += 1
                continue
            lectura["salidas"] += 1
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
                precio_referencia=r["productos_precio_referencia"],
                cantidad_referencia=r["productos_cantidad_referencia"],
                unidad_referencia=r["productos_unidad_medida_referencia"],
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
