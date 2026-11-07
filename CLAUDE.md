# Canasta Inteligente: requisitos

Todo código nuevo o modificado debe cumplir estos requisitos. Prioridad: **I** = imprescindible, **D** = deseable, **O** = opcional.

## Requisitos funcionales

### RF-1 Ingesta de fuentes

| ID | Requisito | Prioridad |
|---|---|---|
| RF-1.1 | Leer el ZIP diario de SEPA desde un archivo local (`data/raw`) o descargarlo desde el portal de datos abiertos. | I |
| RF-1.2 | Descargar sucursales desde el servidor mock: leer `/indice` y pedir cada `/sucursal/{i}.zip`. | I |
| RF-1.3 | Ante una falla o un timeout, reintentar con backoff exponencial hasta N intentos; si sigue fallando, registrar el elemento en la lista de fallidos con su motivo y continuar con el resto. | I |
| RF-1.4 | Guardar una copia de lo descargado en `data/snapshots` y permitir ingestar desde esa copia sin conexión. | D |
| RF-1.5 | Leer el catálogo online de 1 o 2 cadenas respetando robots.txt, los términos de uso, un límite de velocidad y una caché. | O |

### RF-2 Parseo

| ID | Requisito | Prioridad |
|---|---|---|
| RF-2.1 | Leer `comercio.csv`, `sucursales.csv` y `productos.csv` en formato SEPA (separador `|`, UTF-8 con BOM), en streaming. | I |
| RF-2.2 | Tolerar ZIP vacíos, líneas de pie ("Última actualización…"), líneas vacías y filas con una cantidad de columnas incorrecta. Cada fila descartada se cuenta con su motivo; el pie no cuenta como descarte. | I |
| RF-2.3 | Producir `Comercio` por sucursal y `FilaPrecio` por fila de precio, agrupadas en lotes de tamaño configurable. | I |

### RF-3 Zona

| ID | Requisito | Prioridad |
|---|---|---|
| RF-3.1 | Incluir solo las sucursales cuya distancia (haversine) al centro de la zona sea menor o igual al radio. Por defecto: centro (−38.0055, −57.5426), 20 km, lo que deja adentro Mar del Plata y Batán y afuera Miramar. | I |
| RF-3.2 | Si una sucursal no tiene coordenadas válidas, decidir por su localidad (sin tildes ni mayúsculas). | I |
| RF-3.3 | Configurar centro y radio por CLI; radio 0 = todo el país. | I |
| RF-3.4 | No leer los productos de una empresa sin sucursales en la zona. | I |

### RF-4 Normalización

| ID | Requisito | Prioridad |
|---|---|---|
| RF-4.1 | Convertir toda presentación a una unidad base: `kg`, `l` o `un`. | I |
| RF-4.2 | Tomar el tamaño de la descripción si lo indica (incluido el formato `BOT-1000-ml.`); si no, de los campos numéricos de presentación. | I |
| RF-4.3 | Reconocer packs del tipo `20X2GR` o `6 X 1.5 L` y usar la cantidad total. | I |
| RF-4.4 | Precio efectivo = precio de promoción si `0 < promo < lista`; si no, precio de lista. | I |
| RF-4.5 | Precio por unidad = precio efectivo / cantidad en unidad base. | I |
| RF-4.6 | Descartar con motivo `precio_invalido` las filas sin precio de lista válido mayor que 0. | I |

### RF-5 Matching de productos

| ID | Requisito | Prioridad |
|---|---|---|
| RF-5.1 | Un EAN real (`productos_ean = 1` y no todo ceros) identifica al mismo producto en todas las cadenas. | I |
| RF-5.2 | Los productos sin EAN real se vinculan por similitud de texto (descripción normalizada, marca y tamaño) con rapidfuzz, con un umbral configurable. Solo se aceptan coincidencias que lo superan. | I |
| RF-5.3 | El matching se ejecuta en paralelo, repartiendo lotes entre procesos. | I |
| RF-5.4 | Medir precisión y recall sobre una muestra de unos 100 productos etiquetados a mano, guardada en `tests/datos`. | I |

### RF-6 Persistencia

| ID | Requisito | Prioridad |
|---|---|---|
| RF-6.1 | Usar las tablas `comercio`, `producto` y `precio` del esquema en `canasta/db/schema.sql`. | I |
| RF-6.2 | UPSERT con clave única `(producto, comercio, fecha)`: reejecutar una ingesta no duplica datos. | I |
| RF-6.3 | Conservar los precios de fechas anteriores (historial). | D |

### RF-7 Pipeline

| ID | Requisito | Prioridad |
|---|---|---|
| RF-7.1 | Ofrecer un modo secuencial (línea base) y un modo concurrente que, con la misma entrada, dejan la misma base. | I |
| RF-7.2 | Llevar contadores por etapa y mostrarlos al terminar, con la verificación `entradas = salidas + descartes`. | I |
| RF-7.3 | Ante Ctrl+C: dejar de producir, drenar las colas, cerrar el pool y la base y salir sin procesos colgados ni base corrupta. | I |
| RF-7.4 | Opción `--limite` para procesar solo N filas (solo en modo secuencial: en el concurrente el corte no sería reproducible) y `--db` para usar otra base. | I |

### RF-8 Lista de compras y optimizador

| ID | Requisito | Prioridad |
|---|---|---|
| RF-8.1 | Recibir una lista de compras: un ítem por línea, con texto libre y una cantidad opcional (`2 x leche entera 1 l`). | I |
| RF-8.2 | Resolver cada ítem a un producto de la base, prefiriendo el que venden más cadenas. Los ítems sin coincidencia se informan como no encontrados. | I |
| RF-8.3 | Modo A: costo total de la lista en cada sucursal. Por cada ítem faltante se suma una penalización configurable (por defecto, el precio más caro de ese producto en la zona). | I |
| RF-8.4 | Modo B: evaluar las combinaciones de hasta k sucursales (k ≤ 3) entre M candidatas. En cada combinación, cada ítem se compra en la sucursal más barata, y se suma un costo fijo opcional por cada sucursal adicional. | I |
| RF-8.5 | Repartir las combinaciones del modo B en chunks entre procesos. El resultado debe ser idéntico al del cálculo secuencial. | I |
| RF-8.6 | Informar la mejor opción, el detalle por ítem (sucursal, precio, precio por unidad) y el ahorro frente al mejor comercio único, al promedio y al más caro. | I |
| RF-8.7 | Desempatar de forma determinista: menor costo, luego menos sucursales, luego id de sucursal. | I |

### RF-9 Interfaces

| ID | Requisito | Prioridad |
|---|---|---|
| RF-9.1 | CLI `python -m canasta` con los comandos `initdb`, `ingesta`, `resumen`, `buscar` y `optimizar`. | I |
| RF-9.2 | API FastAPI: `GET /resumen`, `GET /buscar`, `POST /optimizar`, más una página mínima con un formulario para la lista y la vista de resultados. | D |
| RF-9.3 | Mostrar la atribución "Fuente: SEPA / Precios Claros, Secretaría de Comercio (CC BY 4.0)" y el aviso "precios informados por las cadenas" en el resultado de `optimizar` y en la página web. | I |

### RF-10 Servidor mock

| ID | Requisito | Prioridad |
|---|---|---|
| RF-10.1 | Simular N sucursales (100 a 1000) en formato SEPA, con latencia, jitter, tasa de error y semilla configurables. | I |
| RF-10.2 | Usar como catálogo los productos reales de la base, o productos sintéticos si la base no existe. | I |
| RF-10.3 | Con la misma semilla, entregar siempre la misma respuesta. | I |

### RF-11 Mediciones

| ID | Requisito | Prioridad |
|---|---|---|
| RF-11.1 | `benchmarks/run_all.py` ejecuta los experimentos E1 a E7 y genera CSV y gráficos en `benchmarks/resultados`. | I |
| RF-11.2 | Registrar el entorno de cada corrida: CPU, núcleos físicos y lógicos, RAM, versión de Python y sistema operativo. | I |
| RF-11.3 | Medir tiempo total, throughput, speedup, eficiencia, latencia p50 y p95, CPU y memoria pico, y la tasa de errores y reintentos. | I |

### RF-12 Extras

| ID | Requisito | Prioridad |
|---|---|---|
| RF-12.1 | Inflación personal calculada a partir del historial de precios de la lista del usuario. | O |
| RF-12.2 | Alertas por Telegram. | O |
| RF-12.3 | Ejecución con un solo comando mediante Docker. | O |

## Requisitos no funcionales

### RNF-1 Integración entre módulos

| ID | Requisito |
|---|---|
| RNF-1.1 | **Una sola configuración:** rutas, zona, tamaños de lote y de cola, cantidad de procesos, reintentos y timeouts se definen en `canasta/config.py`. Ningún módulo repite esos valores escritos a mano; la CLI y la API solo los sobrescriben por parámetro. |
| RNF-1.2 | **Contratos de datos únicos:** las etapas se comunican solo con los tipos de `canasta/models.py` (`Comercio`, `FilaPrecio`, `FilaNormalizada` y los que se agreguen para la lista y el resultado), en lotes `list[...]`, y con el centinela `FIN`. No se pasan diccionarios sueltos entre módulos. Un tipo nuevo se agrega a `models.py`, no a cada módulo. |
| RNF-1.3 | **Una sola lógica por etapa:** cada etapa expone una función de unidad de trabajo, sin estado y a nivel de módulo (por ejemplo `normalizar_lote`). La reutilizan el modo secuencial, el modo concurrente, los tests y los benchmarks. Entre los modos solo cambia la orquestación, nunca la lógica. |
| RNF-1.4 | **Dependencias en una sola dirección:** interfaces (`cli`, `web`) → servicios (`pipeline`, `optimizador`, `consultas`) → base (`db`, `zona`) → `models` y `config`. `models.py` y `config.py` no importan nada del proyecto. Ningún servicio importa una interfaz. |
| RNF-1.5 | **Acceso a la base centralizado:** las conexiones se abren solo con `canasta.db.conexion.conectar`. Solo `Escritor` escribe en la base; las lecturas pasan por `consultas` o por el cargador del optimizador. |
| RNF-1.6 | **Interfaces delgadas:** la CLI y la API validan la entrada, llaman a la misma función de servicio y formatean la salida. No contienen lógica de negocio, y CLI y web dan el mismo resultado para la misma lista. |
| RNF-1.7 | **Contadores homogéneos:** cada etapa devuelve un `Counter` con las claves `entradas`, `salidas` y `descarte_<motivo>`, y el pipeline los agrega por etapa. |
| RNF-1.8 | **Esquema versionado:** todo cambio de tablas se hace en `schema.sql` y se refleja en `models.py`, `escritor.py` y `consultas.py` en el mismo commit. |

### RNF-2 Concurrencia y paralelismo

| ID | Requisito |
|---|---|
| RNF-2.1 | Las tareas de E/S (descargas) usan asyncio + aiohttp con un `Semaphore` por dominio. Las de CPU (parseo pesado, normalización, matching y optimizador) usan `ProcessPoolExecutor`, llamado desde asyncio con `run_in_executor`. Los hilos solo se usan como alternativa comparada en los benchmarks, con una excepción: el escritor corre en un único hilo propio porque `sqlite3` es bloqueante y no debe frenar el event loop. |
| RNF-2.2 | Las etapas se unen con colas con `maxsize` (contrapresión). Cada etapa propaga el centinela al terminar, y la finalización usa `Event` y `TaskGroup`. |
| RNF-2.3 | SQLite tiene un único escritor, que consume una cola; la base está en modo WAL con `synchronous=NORMAL`. El escritor agrupa empresas completas en cada transacción (commit cada `FILAS_POR_TRANSACCION` filas): ninguna empresa queda guardada a medias. |
| RNF-2.4 | Las funciones que se envían a procesos son picklables y reciben datos livianos (lotes de dataclasses o tuplas), nunca conexiones ni objetos grandes. |
| RNF-2.5 | Los resultados son deterministas: misma salida con 1 o N workers, verificada con el hash del resultado. |
| RNF-2.6 | Todo punto de entrada que use multiprocessing tiene el guard `if __name__ == "__main__":` (Windows usa `spawn`). |

### RNF-3 Confiabilidad

| ID | Requisito |
|---|---|
| RNF-3.1 | Ningún dato se pierde: se cumple `entradas = salidas + descartes` en cada etapa, se verifica al final de cada ejecución y se prueba en los tests. |
| RNF-3.2 | Ingesta idempotente: reejecutarla no duplica datos (RF-6.2). |
| RNF-3.3 | Una fuente caída o lenta no aborta la ingesta: hay timeout configurable, reintentos y registro de fallidos. |
| RNF-3.4 | Una interrupción no deja procesos colgados ni la base corrupta. |

### RNF-4 Rendimiento

| ID | Requisito |
|---|---|
| RNF-4.1 | La memoria pico no crece con el tamaño del archivo: lectura en streaming y colas acotadas. |
| RNF-4.2 | `optimizar` responde en menos de 5 s para una lista de hasta 40 ítems con k ≤ 3 y M ≤ 30. |
| RNF-4.3 | Ingesta secuencial de la zona por defecto en menos de 60 s en la máquina de desarrollo. La versión concurrente se compara contra ese valor: el speedup se mide, no se fuerza. |

### RNF-5 Calidad y pruebas

| ID | Requisito |
|---|---|
| RNF-5.1 | Todo módulo tiene tests con pytest, y la suite completa pasa antes de cada commit. |
| RNF-5.2 | Tests obligatorios: `test_no_pierde_resultados`, `test_resultado_determinista`, `test_contador_sin_carrera`, `test_apagado_ordenado`, `test_matching` y `test_optimizador` (casos chicos resueltos a mano). |
| RNF-5.3 | Los tests no dependen de internet ni de `data/canasta.db`: usan fixtures y el mock en proceso. |
| RNF-5.4 | Todo error encontrado se reproduce primero con un test y después se corrige. |

### RNF-6 Mediciones reproducibles

| ID | Requisito |
|---|---|
| RNF-6.1 | Los benchmarks usan el mock local, semillas fijas, `time.perf_counter`, 1 corrida de calentamiento y 5 repeticiones, y reportan mediana y dispersión. |
| RNF-6.2 | Todos los resultados y gráficos se regeneran con un solo script. |

### RNF-7 Portabilidad e instalación

| ID | Requisito |
|---|---|
| RNF-7.1 | Python ≥ 3.12; plataforma principal Windows 11. |
| RNF-7.2 | Instalación con `pip install -e ".[dev]"`. Desde una carpeta limpia corre siguiendo solo el README. |
| RNF-7.3 | Las rutas se resuelven relativas a la raíz del proyecto y todo archivo se abre con codificación UTF-8 explícita. |
| RNF-7.4 | Los datos grandes (`data/raw`, `data/*.db`, `benchmarks/resultados`) no se versionan. |

### RNF-8 Usabilidad

| ID | Requisito |
|---|---|
| RNF-8.1 | Textos, mensajes y salidas en español. Importes en formato argentino (`$1.234,56`). |
| RNF-8.2 | Los mensajes de error indican qué hacer (por ejemplo, qué comando correr). |

### RNF-9 Mantenibilidad

| ID | Requisito |
|---|---|
| RNF-9.1 | Nombres de módulos, funciones y variables en español, como en el código existente. Type hints en las funciones públicas; dataclasses con `slots`. |
| RNF-9.2 | Docstring breve en cada módulo y función pública. Comentarios solo donde la decisión no es obvia. |
| RNF-9.3 | No se agregan dependencias nuevas sin justificarlas; toda dependencia se declara en `pyproject.toml`. |
| RNF-9.4 | Commits chicos, con mensaje en español, que dejan la suite de tests en verde. |
| RNF-9.5 | Se usa `logging` con nivel configurable, y cada etapa registra su inicio, su fin y sus contadores. |
| RNF-9.6 | `docs/funciones.pdf` explica en lenguaje sencillo todas las funciones y clases del sistema. Toda función o clase que se agrega, cambia de nombre o se elimina se refleja en `docs/funciones.toml` (los términos técnicos van entre llaves, `{término}`, y se definen en su diccionario) y el PDF se regenera con `python docs/generar_funciones.py`, en el mismo commit. `tests/test_documentacion.py` falla si falta alguna explicación o si el PDF quedó desactualizado. |

### RNF-10 Datos y legalidad

| ID | Requisito |
|---|---|
| RNF-10.1 | Se cita la fuente SEPA según la licencia CC BY 4.0 (RF-9.3). |
| RNF-10.2 | Todo acceso a sitios de terceros respeta robots.txt, los términos de uso y un límite de velocidad, y usa caché. |
