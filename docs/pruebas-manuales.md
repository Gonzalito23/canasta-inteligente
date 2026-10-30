# Pruebas manuales

Todos los comandos se corren en PowerShell desde la carpeta del proyecto.
Si no activaste el entorno, anteponé `.venv\Scripts\python` en vez de `python`
(o activalo solo para esa terminal con `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`
y después `.venv\Scripts\Activate.ps1`).

## 1. Cargar la base (si no existe)

```
python -m canasta ingesta --secuencial
```

Tarda ~40 s. Al final tiene que decir `conteo OK`. Carga las 54 sucursales de Mar del Plata y Batán.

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
curl.exe -o sucursal0.zip http://127.0.0.1:8080/sucursal/0.zip
```

Cada descarga tarda ~200 ms. Con `--tasa-error 0.5` la mitad de los pedidos responde 503.
Se corta con Ctrl+C.

## Qué todavía no se puede probar

- `ingesta` sin `--secuencial` (pipeline concurrente): T7–T10.
- `optimizar` (lista de compras → mejor supermercado): T14–T16.
