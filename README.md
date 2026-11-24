# Canasta Inteligente

Recibe una lista de compras y responde en qué supermercado (o combinación de hasta k
supermercados) conviene comprarla, comparando precio por unidad de medida.

Datos: SEPA / Precios Claros (Secretaría de Comercio), licencia CC BY 4.0.
Son los precios que informan las cadenas, no una foto de la góndola.
La base incluida es un recorte procesado de esos datos: solo Mar del Plata y Batán, con los productos normalizados.
datos.produccion.gob.ar/dataset/sepa-precios

## Instalación

El repositorio ya trae los precios cargados: **no hace falta bajar nada de SEPA** para usarlo.

Necesitás [Python 3.12](https://www.python.org/downloads/) (en Windows, marcá *Add python.exe to PATH*
al instalarlo; `python --version` tiene que decir 3.12 o más) e internet para el paso 3 y para ver el mapa.

1. Descargá el repositorio: botón verde **Code → Download ZIP** y descomprimilo
   (o `git clone https://github.com/Gonzalito23/canasta-inteligente.git`).
2. Abrí una terminal dentro de la carpeta descomprimida.
3. Instalá y levantá el sistema:

   **Windows (PowerShell)**

   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -e ".[dev]"
   .venv\Scripts\python -m canasta.web
   ```

   **Linux o macOS** (el sistema se probó en Windows 11)

   ```bash
   python3.12 -m venv .venv
   .venv/bin/python -m pip install -e ".[dev]"
   .venv/bin/python -m canasta.web
   ```

4. Abrí <http://127.0.0.1:8000> en el navegador. Para cerrar el servidor, `Ctrl+C` en la terminal.

Las próximas veces alcanza con el último comando. La primera vez crea `data/canasta.db` a partir de
`data/canasta-inicial.zip`, con los precios del 28/10, el 7/11 y el 19/11 de 2026 de las 47 sucursales
de Mar del Plata y Batán.

## Actualizar los precios (opcional)

1. Entrá a [SEPA Precios](https://datos.produccion.gob.ar/dataset/sepa-precios) y descargá el archivo
   del día que quieras. Hay uno por día de la semana (`sepa_lunes.zip`, `sepa_martes.zip`...) y pesa
   unos 330 MB.
2. Guardalo en `data/raw/` sin cambiarle el nombre.
3. Cerrá el servidor si está abierto y cargá el archivo (suele tardar menos de un minuto):

   ```powershell
   .venv\Scripts\python -m canasta ingesta
   ```

   Usa el ZIP más reciente de `data/raw`; para elegir otro, agregá `--archivo data\raw\sepa_lunes.zip`.
4. Revisá lo cargado con `.venv\Scripts\python -m canasta resumen` y volvé a levantar la página.

(En Linux o macOS, cambiá `.venv\Scripts\python` por `.venv/bin/python`.)

- Los precios nuevos **se suman** a los anteriores: el sistema compara con el último precio de cada
  producto en cada sucursal. Cargar dos veces el mismo archivo no duplica nada.
- La búsqueda y los resultados se actualizan solos. La fecha y las cifras de la portada son texto fijo
  de `canasta/web/static/index.html`: si querés que coincidan, hay que editarlas a mano.
- Para volver a los datos originales, cerrá el servidor y borrá `data/canasta.db`, `data/canasta.db-wal`
  y `data/canasta.db-shm`: se crean de nuevo al levantarlo.
- Para arrancar sin precios viejos, borrá esos mismos archivos y corré `python -m canasta initdb` antes
  de la ingesta.
- Para publicar los datos nuevos en el repositorio, corré `python -m canasta empaquetar`, que actualiza
  `data/canasta-inicial.zip`, y commiteá ese archivo.

## Comandos

Con el entorno activado (`.venv\Scriptsctivate` en Windows, `source .venv/bin/activate` en Linux o macOS):

```bash
python -m canasta initdb                     # crea una base vacía, si todavía no hay ninguna
python -m canasta empaquetar                 # guarda la base en data/canasta-inicial.zip
python -m canasta ingesta                    # pipeline concurrente sobre el ZIP de SEPA (Mar del Plata + Batán)
python -m canasta ingesta --secuencial       # línea base, mismo resultado
python -m canasta ingesta --fuente mock      # descarga concurrente desde el mock (levantarlo antes)
python -m canasta ingesta --secuencial --radio-km 0   # todo el país
python -m canasta resumen                    # qué hay en la base
python -m canasta buscar leche entera --detalle   # comparar precios entre cadenas
python -m canasta optimizar lista.txt --k 2   # mejor sucursal (o combinación de hasta 3) y ahorro
python -m canasta optimizar lista.txt --cerca -38.0016 -57.5502 --cercanas 5   # solo en las 5 más cercanas (hasta 20 km)
python -m canasta.web                        # página y API en http://127.0.0.1:8000 (documentación en /docs)
python -m mock_server --n 500 --latencia-ms 200   # servidor mock en http://127.0.0.1:8080
python benchmarks/run_all.py                 # regenera CSV y gráficos (E1 tarda unas 3 horas)
python benchmarks/run_all.py --experimentos E2,E3,E4   # solo algunos experimentos
python benchmarks/evaluar_matching.py evaluar          # precisión y recall del matching (muestra etiquetada)
python benchmarks/problema_ctrl_c.py                   # T19: Ctrl+C con el pool, antes y después (Windows)
pytest
```

Guía paso a paso para probar a mano: [docs/pruebas-manuales.md](docs/pruebas-manuales.md).

## Estructura

| Carpeta | Contenido |
|---|---|
| `canasta/pipeline` | colectores (asyncio) → parsers → normalización/matching (procesos) → escritor único |
| `canasta/db` | esquema SQLite (WAL) y conexión |
| `canasta/optimizador` | comercio único y combinaciones de hasta k comercios en paralelo |
| `canasta/web` | API FastAPI + página mínima |
| `mock_server` | N sucursales falsas en formato SEPA (catálogo real de la base), con latencia, jitter y tasa de error configurables |
| `benchmarks` | experimentos E1–E7 |
| `tests` | corrección y concurrencia |
| `data` | `canasta-inicial.zip`: la base lista para usar; los ZIP de SEPA y las bases de trabajo no se versionan |
