"""Configuración central: rutas y parámetros de concurrencia."""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DATA_DIR = RAIZ / "data"
DB_PATH = Path(os.environ.get("CANASTA_DB", DATA_DIR / "canasta.db"))

# Zona del MVP: Mar del Plata + Batán (partido de General Pueyrredon); deja afuera Miramar (~35 km).
CENTRO = (-38.0055, -57.5426)
RADIO_KM = 20.0
# Respaldo si una sucursal no informa coordenadas.
LOCALIDADES = ("mar del plata", "batan")

N_PROCESOS = os.cpu_count() or 4
MAX_CONEXIONES_POR_DOMINIO = 16
TAM_COLA = 100          # maxsize de las colas -> contrapresión
TAM_LOTE = 1_000        # filas por tarea enviada al pool
REINTENTOS = 3
TIMEOUT_HTTP = 10       # segundos
