# T19: Ctrl+C rompía el pool de procesos

## Qué pasaba

En Windows, Ctrl+C (o Ctrl+Break) llega a **todos** los procesos de la consola, no solo al
principal: también a los del `ProcessPoolExecutor` de la ingesta concurrente. Esos procesos no
tenían ningún manejador, así que morían en el acto.

El principal sí manejaba la señal (activa `parar` para un apagado ordenado, RF-7.3), pero recién
se enteraba de que sus procesos habían muerto cuando les mandaba la empresa siguiente:
`BrokenProcessPool` ("A child process terminated abruptly"). La ingesta terminaba con error, sin
el resumen ni la verificación del conteo, y se perdían las empresas que estaban en proceso.

## Cómo se reprodujo

`benchmarks/problema_ctrl_c.py` levanta el mock (200 sucursales, 100 ms de latencia), lanza
`python -m canasta ingesta --fuente mock --procesos 2` en un grupo de procesos propio y, cuando el
mock ya atendió 10 pedidos, le manda `CTRL_BREAK_EVENT` (lo que recibe la consola con Ctrl+C).

- **Antes:** la misma ingesta, pero con el pool sin el inicializador (como estaba antes de la
  corrección). El cambio vive solo dentro del script; el código del proyecto no lo tiene.
- **Después:** el código actual.

```
python benchmarks/problema_ctrl_c.py
```

## Medición

Tres corridas de cada caso (Windows 11, Python 3.12), en `benchmarks/resultados/t19_ctrl_c.csv`:

| Caso | Código de salida | Pool | Conteo | Precios guardados | Base |
|---|---|---|---|---|---|
| Antes | 1 (error) en 3 de 3 | roto en 3 de 3 | sin verificar | 208 | sana |
| Después | 0 en 3 de 3 | entero | `conteo OK` en 3 de 3 | 262 (las 10 sucursales descargadas) | sana |

Antes se perdían 54 filas: las de las sucursales que estaban en los procesos cuando llegó la
señal. La base quedaba sana igual, porque el escritor guarda cada empresa entera o nada (RNF-2.3).
En los dos casos el programa termina en menos de medio segundo después de la señal.

## Corrección

`canasta/pipeline/coordinador.py`, `_inicializar_proceso`: el inicializador de cada proceso del
pool ignora `SIGINT` y `SIGBREAK` y espera en una barrera hasta que todos los procesos lo hicieron.
La interrupción la maneja solo el principal, que deja de producir, termina lo que está en curso y
cierra el pool (RF-7.3, RNF-3.4). La barrera cubre el arranque: un proceso que todavía no
ignoraba la señal también rompía el pool.

## Evidencia

- `tests/test_problema_ctrl_c.py`: el caso "antes" termina con el pool roto y el caso "después"
  termina con `conteo OK`.
- `tests/test_coordinador.py::test_ctrl_c_real_en_la_cli` y `test_apagado_ordenado`: la
  interrupción real contra la CLI y el apagado ordenado, sin procesos vivos al terminar.
