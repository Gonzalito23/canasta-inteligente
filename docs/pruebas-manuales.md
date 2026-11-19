# Pruebas manuales

Todos los comandos se corren en PowerShell desde la carpeta del proyecto.
Si no activaste el entorno, anteponé `.venv\Scripts\python` en vez de `python`
(o activalo solo para esa terminal con `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`
y después `.venv\Scripts\Activate.ps1`).

## 1. Cargar la base (si no existe)

```
python -m canasta ingesta
```

Usa el modo concurrente (tarda ~25 s en un disco rígido). Al final tiene que decir `conteo OK`.
Carga las sucursales de Mar del Plata y Batán (55 con el archivo del 19/11/2026, 47 de ellas con precios). La tabla muestra, por etapa, cuánto entró,
cuánto salió y cuánto se descartó y por qué.

## 2. Ver qué hay cargado

```
python -m canasta resumen
```

Fecha de los precios y, por cadena, cuántas sucursales, productos y precios hay.

## 3. Buscar productos y comparar precios

```
python -m canasta buscar leche entera
python -m canasta buscar yerba playadito --detalle
python -m canasta buscar aceite girasol --cadena coto
python -m canasta buscar fideos --limite 30
```

- Busca productos que contengan **todas** las palabras (en la descripción o la marca); no importan mayúsculas ni tildes.
- Primero aparecen los productos que venden más cadenas (los más comparables).
- `Más barato` / `Más caro`: precio mínimo y máximo entre todas las sucursales (si hay promo, cuenta la promo).
- `$/kg·l·un`: precio del más barato llevado a 1 kg, 1 litro o 1 unidad.
- `--detalle`: la sucursal más barata de cada cadena.
- `--cadena`: solo productos que vende esa cadena (texto parcial: `coto`, `dia`, `toledo`…).

Ideas para probar: buscar algo con tamaños distintos (`gaseosa coca`) y comparar el `$/l`;
buscar marcas propias (`marca dia`, `cuisine`); buscar algo que no exista y ver el mensaje.

## 4. Ver que reejecutar no duplica

```
python -m canasta --db data\prueba.db ingesta --secuencial --limite 5000
python -m canasta --db data\prueba.db ingesta --secuencial --limite 5000
python -m canasta --db data\prueba.db resumen
```

El resumen tiene que mostrar 5000 precios, no 10000. Después: `Remove-Item data\prueba.db*`.

## 5. Probar otra zona

```
python -m canasta --db data\otra.db ingesta --secuencial --centro=-34.6037,-58.3816 --radio-km 3
python -m canasta --db data\otra.db resumen
```

Ese ejemplo carga el microcentro de CABA: 209 sucursales y ~800.000 precios, tarda ~2 minutos. El `=` en `--centro=` es necesario porque la latitud empieza con `-`. `--radio-km 0` carga todo el país (tarda varios minutos).

## 6. Servidor mock

Terminal 1:

```
python -m mock_server --n 20 --latencia-ms 200
```

Terminal 2:

```
curl.exe http://127.0.0.1:8080/indice
curl.exe -o data\sucursal0.zip http://127.0.0.1:8080/sucursal/0.zip
```

Cada descarga tarda ~200 ms. Con `--tasa-error 0.5` la mitad de los pedidos responde 503;
con `--fallas-iniciales 2` cada sucursal falla sus 2 primeros pedidos y anda al tercero.
Se corta con Ctrl+C.

## 7. Descargas concurrentes (T7)

Todas estas pruebas usan dos terminales: en la **terminal 1** el mock (se corta con Ctrl+C y se
vuelve a levantar con otras opciones), en la **terminal 2** la ingesta contra una base de prueba.
Los tiempos de referencia son de la máquina de desarrollo (SSD, 16 núcleos); incluyen unos 3 s
de arranque de los procesos.

### 7.1 Muchas descargas a la vez

Terminal 1: `python -m mock_server --n 50 --latencia-ms 200`

```
python -m canasta --db data\guia.db ingesta --fuente mock --concurrencia 1
python -m canasta --db data\guia.db ingesta --fuente mock --concurrencia 32 --max-por-dominio 32
```

| Concurrencia | Tiempo | Por qué |
|---|---|---|
| 1 | ~12 s | 50 esperas de 200 ms, una detrás de otra |
| 32 | ~3 s | las esperas se superponen; casi todo es el arranque de procesos |

### 7.2 Tope por servidor (Semaphore por dominio)

Con el mismo mock:

```
python -m canasta --db data\guia.db ingesta --fuente mock --concurrencia 32 --max-por-dominio 2
```

Tarda ~7 s aunque haya 32 trabajadores: al mismo servidor nunca van más de 2 pedidos a la vez.
Es lo que evita saturar (o que nos bloquee) un sitio real.

### 7.3 Reintentos

Terminal 1: `python -m mock_server --n 50 --latencia-ms 50 --fallas-iniciales 2`
(cada sucursal falla sus 2 primeros pedidos con 503 y responde bien al tercero).

```
python -m canasta --db data\guia.db ingesta --fuente mock --reintentos 3
python -m canasta --db data\guia.db ingesta --fuente mock --reintentos 1
```

- Con 3 reintentos: `descargas 50 50 0 (reintentos: 100)`: todas se bajan al tercer intento.
- Con 1 reintento: `descargas 50 0 50 http_503: 50` y la lista de `descargas fallidas`.
  La ingesta **no se corta**: termina con `conteo OK` y registra cada fallida con su motivo.

Reiniciar el mock entre las dos corridas: cuenta los intentos desde que arrancó.

### 7.4 Timeout

Terminal 1: `python -m mock_server --n 20 --latencia-ms 500`

```
python -m canasta --db data\guia.db ingesta --fuente mock --timeout 0.2 --reintentos 1
```

Ningún pedido responde a tiempo: `descargas 20 0 20 timeout: 20`, cada uno con 2 intentos.

### 7.5 Servidor apagado

Con el mock **cortado**:

```
python -m canasta --db data\guia.db ingesta --fuente mock
```

Termina enseguida con el mensaje: `No se pudo leer el índice de http://127.0.0.1:8080 ...
¿Está corriendo el servidor? Levantalo con: python -m mock_server`.

## 8. Pipeline concurrente (T8)

### 8.1 Secuencial contra concurrente, mismo resultado

Con el ZIP de SEPA (sin mock):

```
python -m canasta --db data\cmp_sec.db ingesta --secuencial
python -m canasta --db data\cmp_con.db ingesta
```

~46 s contra ~23 s, y las dos tablas por etapa son idénticas. Para comparar el contenido de las bases:

```
python -c "from canasta.consultas import huella; from canasta.db.conexion import conectar; from pathlib import Path; print(huella(conectar(Path('data/cmp_sec.db'))) == huella(conectar(Path('data/cmp_con.db'))))"
```

Tiene que imprimir `True`. Lo mismo con el mock
(terminal 1: `python -m mock_server --n 100 --latencia-ms 100 --tasa-error 0.1`, ~22 s contra ~5,5 s),
pero **reiniciando el mock antes de cada corrida**: sus fallas dependen de cuántas veces se pidió
cada sucursal desde que arrancó.

### 8.2 Cantidad de procesos

```
python -m canasta --db data\guia.db ingesta --procesos 4
python -m canasta --db data\guia.db ingesta --procesos 16
```

Con 4 procesos tarda ~19 s y con 16 ~23 s: más procesos no siempre es mejor. Arrancar 16 cuesta
más de lo que ahorran, porque el trabajo se reparte de a empresa y la más grande (DIA, ~14 s)
marca el piso. Material para explicar la ley de Amdahl.

### 8.3 Reejecutar no duplica

Correr dos veces `python -m canasta --db data\guia.db ingesta` y después
`python -m canasta --db data\guia.db resumen`: tiene que decir **200957** precios, no el doble.

### 8.4 Apagado ordenado (Ctrl+C)

Terminal 1: `python -m mock_server --n 300 --latencia-ms 200`

```
python -m canasta --db data\corte.db ingesta --fuente mock --concurrencia 2
```

Apretar **Ctrl+C** a mitad de camino. Deja de descargar, termina y guarda lo que estaba en curso
y muestra `Ingesta interrumpida: se guardó completo todo lo que estaba en curso.` y `conteo OK`.
Un segundo Ctrl+C corta sin esperar.

### 8.5 Errores de uso

```
python -m canasta --db data\guia.db ingesta --limite 100
```

Responde que `--limite` solo funciona con `--secuencial`: en el modo concurrente las empresas se
procesan a la vez y el corte no sería reproducible.

### Limpieza

```
Remove-Item data\guia.db*, data\cmp_*.db*, data\corte.db*
```

## 9. Optimizar una lista de compras

Necesita la base con una ingesta hecha (`data\canasta.db`). Crear `lista.txt` con un producto por
renglón y una cantidad opcional:

```
2 x leche entera 1 l
yerba 1 kg
tomate perita 1 kg
papa
unicornio azul
```

```
python -m canasta optimizar lista.txt --k 2
```

Muestra la mejor opción (hasta 2 sucursales), qué producto se eligió para cada renglón, en qué
sucursal conviene y a qué precio, «unicornio azul» como no encontrado, el ahorro frente a la mejor
sucursal única, al promedio y a la más cara, y al final la fuente (SEPA, CC BY 4.0) con el aviso de
precios informados por las cadenas. Para probar:

- `--k 1`: una sola sucursal; si le falta algún ítem, aparece «no se consigue» con su penalización.
- `--costo-fijo 5000`: cada sucursal adicional suma $5.000; con un valor alto gana una sola.
- `--k 4`: responde que k va de 1 a 3.
- Un ítem ambiguo («tomate perita» sin tamaño) puede elegir el envasado: agregarle el tamaño lo resuelve.
- `--cerca -38.0016 -57.5502 --cercanas 5`: compara solo en las 5 sucursales más cercanas a San Luis
  y Alberti; arriba dice en cuántas y a qué distancia está la más lejana.
- `--cerca -34.61 -58.43 --cercanas 5` (Buenos Aires): responde que no hay sucursales a menos de 20 km.

## 10. El mapa de la página

Con `python -m canasta.web` corriendo, abrir http://127.0.0.1:8000/#lista.

- El mapa muestra las 47 sucursales en gris; las de la mejor opción, con su nombre y su color. Cada
  sucursal tiene un color pastel (al azar en cada carga de la página): el mismo en su nombre arriba
  del resultado, en las filas de la tabla que se compran ahí y en el mapa.
- La rueda del mouse hace zoom cuando el puntero está sobre el mapa.
- Tocar el mapa cerca de tu casa: aparece un punto azul con borde punteado, que se puede arrastrar o
  mover con otro clic. Todavía no se calcula nada. «Confirmar ubicación»: el punto queda fijo, las 5
  sucursales más cercanas se pintan de verde y el resultado dice «En tus 5 sucursales más cercanas,
  hasta X km». Los clics en el mapa ya no mueven el punto; para moverlo, «Cambiar ubicación».
- Cambiar el 5 por otro número: el resultado se vuelve a calcular.
- «Usar mi ubicación»: el navegador pide permiso y propone esa ubicación (hay que confirmarla). En
  una computadora suele ubicar por internet; si te deja a más de 20 km de todas las sucursales, la
  página pide marcar la ubicación en el mapa. Si la marcás a mano lejos de la ciudad, dice que no
  hay sucursales a menos de 20 km.
- «Comparar en todas las sucursales» vuelve a calcular con las 47.
- Sin internet no se ven las calles, pero los puntos y el cálculo funcionan igual.
