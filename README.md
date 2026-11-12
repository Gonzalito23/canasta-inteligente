# Canasta Inteligente

Recibe una lista de compras y responde en qué supermercado (o combinación de hasta k
supermercados) conviene comprarla, comparando precio por unidad de medida.

Datos: SEPA / Precios Claros (Secretaría de Comercio), licencia CC BY 4.0.
Son los precios que informan las cadenas, no una foto de la góndola.
datos.produccion.gob.ar/dataset/sepa-precios

## Instalación (Python 3.12)

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

## Uso

```bash
python -m canasta initdb                     # crea el esquema SQLite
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
| `data` | muestras y snapshots de SEPA (no se versionan) |
