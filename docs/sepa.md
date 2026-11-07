# SEPA: formato real (explorado el 29/10/2026)

Fuente: https://datos.produccion.gob.ar/dataset/sepa-precios (CC BY 4.0).
Muestra: `data/raw/sepa_miercoles.zip` (precios del 28/10/2026, 322 MB comprimido, ~1,6 GB de CSV).

## Estructura

- El portal mantiene 7 ZIP rotativos, uno por día de la semana (`sepa_lunes.zip` … `sepa_domingo.zip`).
- **ZIP anidado:** `AAAA-MM-DD/sepa_{n}_comercio-sepa-{id}_{fecha}.zip`, uno por empresa (16 en la muestra).
  Cada uno trae `comercio.csv`, `sucursales.csv` y `productos.csv`.
- Archivos de colector naturales: un ZIP interno = una unidad de trabajo para el pipeline.
- Un ZIP interno vino **vacío** (0 bytes, comercio 36) → hay que tolerarlo y contarlo como descartado.

## Formato CSV

- Separador `|`, UTF-8 **con BOM** (`utf-8-sig`), sin comillas.
- Al final: una línea vacía (a veces `" "` o `"\x00"`) y una línea `Última actualización: <fecha>`
  con variantes de tildes y mayúsculas → descartar líneas que no tienen la cantidad de columnas del encabezado.

### comercio.csv
`id_comercio | id_bandera | comercio_cuit | comercio_razon_social | comercio_bandera_nombre | comercio_bandera_url | comercio_ultima_actualizacion | comercio_version_sepa`

Ojo: Comodín (comercio 6, Jujuy) tiene saltos de línea dentro de campos de `sucursales.csv`: 111 líneas quedan con columnas de menos y se descartan con motivo `columnas`. Ninguna es de Mar del Plata.

Ojo: hay campos con espacios de relleno (`"Sup. Unicoop        "`) → `strip()`.
Algunas empresas tienen fecha de actualización vieja (Unicoop: 2025-06-11) → filtrar por antigüedad.

### sucursales.csv
`id_comercio | id_bandera | id_sucursal | sucursales_nombre | sucursales_tipo | calle | numero | latitud | longitud | observaciones | barrio | codigo_postal | localidad | provincia (ISO, ej. AR-B, AR-C) | horarios lunes…domingo`

### productos.csv (≈14,3 millones de filas en total)
`id_comercio | id_bandera | id_sucursal | id_producto | productos_ean | productos_descripcion | productos_cantidad_presentacion | productos_unidad_medida_presentacion | productos_marca | productos_precio_lista | productos_precio_referencia | productos_cantidad_referencia | productos_unidad_medida_referencia | productos_precio_unitario_promo1 | productos_leyenda_promo1 | productos_precio_unitario_promo2 | productos_leyenda_promo2`

## Zona: Mar del Plata + Batán

El texto de la localidad y el código postal no sirven solos:

- DIA carga la localidad como `"BUENOS AIRES"` y el código postal como `00007600`.
- Los Carrefour Market vienen sin código postal y **sin provincia**.

Lo único completo son las coordenadas. Filtro (`canasta/zona.py`): radio de 20 km desde (−38.0055, −57.5426) con haversine. Entra Batán (~15 km) y queda afuera Miramar (~35 km). Si una sucursal no informa coordenadas, se usa como respaldo la localidad ("mar del plata" o "batan", sin tildes).

El filtro se aplica en el parser, antes de escribir. Si una empresa no tiene sucursales en la zona, su archivo de productos ni se lee.

Resultado con la muestra del 28/10 (`ingesta --secuencial`, 36 s):

| Cadena | Sucursales con precios | Precios |
|---|---|---|
| Toledo | 20 | 42.506 |
| Supermercados DIA | 9 | 39.789 |
| Disco | 5 | 28.167 |
| Cooperativa Obrera | 5 | 23.740 |
| Hipermercado Carrefour | 1 | 22.490 |
| Carrefour Market | 2 | 16.062 |
| Vea | 3 | 15.490 |
| Coto | 1 | 12.713 |

- 54 sucursales en la zona; 8 no informan precios ese día (los 5 Carrefour "MINI" y 3 de Toledo).
- 200.957 precios y 37.395 productos (35.773 con EAN real).
- 8.173 productos aparecen en 3 o más cadenas: es la base para comparar.
- Después de T12 quedan 48 productos sin unidad: papel higiénico, film y rollos de cocina vendidos por metro o m², que no tienen unidad base `kg`, `l` o `un`.

## Implicancias para el modelo

| Tema | Hallazgo | Decisión |
|---|---|---|
| Clave de comercio | La sucursal se identifica por `(id_comercio, id_bandera, id_sucursal)` | `comercio.id` = `"{id_comercio}-{id_bandera}-{id_sucursal}"`; la cadena sale de `comercio_bandera_nombre` |
| EAN | `id_producto` tiene 13 dígitos. `productos_ean=1` → es un EAN real (98 % en Carrefour). `productos_ean=0` → código interno, rellenado con ceros (`0000000000490` = PEPINO) | Matchear por EAN solo si `productos_ean=1`; si no, usar el respaldo por similitud de texto |
| Unidades | No están normalizadas: `KG`, `Kg `, `kgm`, `kgr`, `GRM`, `gr.`, `L`, `lt`, `ltr`, `ML`, `CM3`, `CC`, `cmq`, `UNI`, `EA`, `cu`, `unidad`, `Precio x 1 Kg`, `Precio x 100 Gr`… | Tabla de alias → `kg` / `l` / `un` (T12) |
| Presentación | Hay dos formas de informarla: `cantidad_presentacion=27, unidad=GR` o bien `1 UNI` con el tamaño en `cantidad_referencia` y en el texto ("X 500 GRS"). Cencosud carga mal los campos (`1.00 \| ml.` para una botella de 1 L) | Orden (T12): peso o volumen del texto, peso o volumen de los campos, unidades del texto ("X 30 UNI"), unidades de los campos |
| Precio por unidad | `precio_referencia` ya viene calculado, pero con bases distintas (por kg, por 100 g o por litro según la cadena) | Recalcularlo nosotros con la cantidad normalizada; usar el de la cadena solo para validar |
| Packs | "6 X 50 GRS" es un pack, pero "LATITUD 33 X 750 CC" o "ACEITE 20W 50 X 4L" no: con el texto solo no se distinguen | El total se usa solo si lo confirman los campos o `precio_lista / precio_referencia` (±10 %); si no, el tamaño de una unidad (T12) |
| Promos | Promo1 aparece en ~5 % de las filas; la leyenda suele ser genérica ("Producto en Oferta"); promo2 casi siempre vacía | `precio_promo` = `precio_unitario_promo1` si viene; las promociones bancarias quedan fuera de alcance |
| Volumen | Un archivo de DIA tiene 4,2 millones de filas; el de Carrefour, 3,5 millones (470 MB) | Leer en streaming y filtrar por zona temprano (ver la sección Zona) |
