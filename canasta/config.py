"""Configuración central: rutas y parámetros de concurrencia."""
import os
from dataclasses import dataclass
from pathlib import Path

import psutil

RAIZ = Path(__file__).resolve().parent.parent
DATA_DIR = RAIZ / "data"
DB_PRINCIPAL = DATA_DIR / "canasta.db"
DB_PATH = Path(os.environ.get("CANASTA_DB", DB_PRINCIPAL))
BASE_INICIAL = DATA_DIR / "canasta-inicial.zip"   # la base que trae el repositorio, lista para usar

# Zona del MVP: Mar del Plata + Batán (partido de General Pueyrredon); deja afuera Miramar (~35 km).
CENTRO = (-38.0055, -57.5426)
RADIO_KM = 20.0
# Respaldo si una sucursal no informa coordenadas.
LOCALIDADES = ("mar del plata", "batan")

# Un proceso por núcleo físico: para trabajo de CPU los núcleos lógicos extra (hyperthreading) rinden
# poco, y en Windows lanzar 16 procesos a la vez hacía fallar el arranque del pool con frecuencia
# (WinError 6; con 4 u 8 no falló en las pruebas). Se puede pedir otro valor con --procesos.
N_PROCESOS = psutil.cpu_count(logical=False) or os.cpu_count() or 4
# En Windows, a veces un proceso muere al arrancar con "WinError 6" y rompe el pool: como todavía no
# se procesó nada, se crea otro, hasta esta cantidad de veces.
INTENTOS_ARRANQUE_POOL = 3
TAM_COLA = 100          # maxsize de las colas -> contrapresión
TAM_LOTE = 1_000        # filas por lote de normalización y escritura
FILAS_POR_TRANSACCION = 50_000   # el escritor hace commit cada ~N filas (siempre entre empresas completas)

# Matching de productos sin EAN (RF-5.2, RF-5.3)
UMBRAL_SIMILITUD = 90.0     # 0-100; con 85 ya se mezclan cortes distintos ("bife ancho" con "bife angosto")
TAM_CHUNK_MATCHING = 250    # productos sin EAN por tarea enviada a un proceso

# Optimizador (RF-8.3, RF-8.4)
K_COMERCIOS = 2             # máximo de sucursales a combinar por defecto
K_MAXIMO = 3                # tope que aceptan la CLI y la API
M_CANDIDATAS = 20           # sucursales candidatas (las mejores del modo A) entre las que se combina
COSTO_FIJO = 0.0            # $ por cada sucursal adicional (traslado)
PENALIZACION = None         # $ por unidad faltante; None = el precio más caro de ese producto en la zona
CERCANAS = 5                # sucursales más cercanas que propone la web cuando se marca una ubicación
DISTANCIA_MAXIMA_KM = 20.0  # solo cuentan como cercanas las que quedan a esta distancia o menos
TAM_CHUNK_OPTIMIZADOR = 5_000         # combinaciones por tarea enviada a un proceso (RF-8.5)
# Trabajo (combinaciones x ítems) desde el que conviene repartir entre procesos. Medido en E4:
# arrancar el pool cuesta ~0,6 s; con 251.175 combinaciones y 10 ítems (2,5 millones) no se gana
# nada, con 20 ítems (5 millones) ya es 1,5 veces más rápido. Una lista de 40 ítems con M = 30 y
# k = 3 (181.000) se calcula en 0,05 s en el proceso principal.
MIN_TRABAJO_PARALELO = 5_000_000

# Descargas (colectores asíncronos)
MOCK_URL = "http://127.0.0.1:8080"
CONCURRENCIA_DESCARGAS = 16       # descargas simultáneas en total
MAX_CONEXIONES_POR_DOMINIO = 16   # tope por dominio (Semaphore), para no saturar ni ser bloqueados
REINTENTOS = 3                    # reintentos después del primer intento
BACKOFF_BASE = 0.5                # segundos; la espera se duplica en cada reintento
TIMEOUT_HTTP = 10                 # segundos por pedido

# Atribución de la fuente (RF-9.3, RNF-10.1): la muestran la CLI y la web junto al resultado.
ATRIBUCION = "Fuente: SEPA / Precios Claros, Secretaría de Comercio (CC BY 4.0)"
AVISO_PRECIOS = "Aviso: precios informados por las cadenas; pueden diferir de los de la góndola."

# Página web y API (RF-9.2): python -m canasta.web
WEB_HOST = "127.0.0.1"
WEB_PUERTO = 8000

# Logging (RNF-9.5): DEBUG, INFO, WARNING o ERROR. La CLI lo cambia con --log.
NIVEL_LOG = os.environ.get("CANASTA_LOG", "WARNING")


@dataclass(frozen=True)
class ConfigDescargas:
    """Parámetros de los colectores. La CLI, los tests y los benchmarks los sobrescriben con `replace`."""
    concurrencia: int = CONCURRENCIA_DESCARGAS
    max_por_dominio: int = MAX_CONEXIONES_POR_DOMINIO
    reintentos: int = REINTENTOS
    backoff_base: float = BACKOFF_BASE
    timeout: float = TIMEOUT_HTTP
