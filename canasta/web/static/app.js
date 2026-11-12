// Canasta Inteligente: la herramienta de la página. Busca productos mientras se escribe
// (GET /sugerencias), arma la canasta con sus cantidades y la vuelve a calcular en cada cambio
// (POST /optimizar con los productos elegidos). La lista arranca vacía y el botón "Limpiar lista"
// la vuelve a dejar así. Con una ubicación en el mapa (cerca.js), el cálculo se hace solo en las
// sucursales más cercanas.

import { iniciarCerca } from './cerca.js';
import { colorDe } from './colores.js';

const raiz = document.querySelector('[data-app]');
if (raiz) iniciar(raiz);

function iniciar(app) {
  const entrada = app.querySelector('#buscar');
  const lista = app.querySelector('#sugerencias');
  const items = app.querySelector('[data-items]');
  const cuenta = app.querySelector('[data-cuenta]');
  const resultado = app.querySelector('[data-resultado]');
  const plegable = app.querySelector('[data-plegable]');
  const resumen = app.querySelector('[data-resumen]');
  // En el teléfono la lista arranca plegada (el resultado queda a la vista); desde 640, siempre abierta.
  const telefono = window.matchMedia('(max-width: 639px)');
  const ajustarPlegado = () => { if (plegable) plegable.open = !telefono.matches; };
  ajustarPlegado();
  telefono.addEventListener('change', ajustarPlegado);
  const limpiar = app.querySelector('[data-limpiar]');
  const canasta = [];            // { codigo, descripcion, presentacion, cantidad }: arranca vacía

  let sugeridas = [], marcada = -1, pedidoSug = 0, pedidoOpt = 0, esperaSug, esperaOpt;
  const cerca = iniciarCerca(document.querySelector('[data-cerca]'), () => recalcular());

  // "Limpiar lista": saca todos los productos y lo escrito en el buscador. La ubicación del mapa
  // queda como está.
  limpiar.addEventListener('click', () => {
    canasta.length = 0;
    entrada.value = '';
    clearTimeout(esperaSug);
    pedidoSug++;                     // una sugerencia que todavía no llegó ya no se muestra
    cerrar();
    dibujarLista();
    recalcular();
    entrada.focus();
  });

  // --- sugerencias -------------------------------------------------------------------------
  entrada.addEventListener('input', () => {
    clearTimeout(esperaSug);
    const q = entrada.value.trim();
    if (q.length < 2) return cerrar();
    esperaSug = setTimeout(() => sugerir(q), 150);
  });

  entrada.addEventListener('keydown', e => {
    if (lista.hidden && e.key !== 'ArrowDown') return;
    if (e.key === 'ArrowDown') { e.preventDefault(); if (lista.hidden && sugeridas.length) abrir(); marcar(Math.min(marcada + 1, sugeridas.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); marcar(Math.max(marcada - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (sugeridas[marcada]) agregar(sugeridas[marcada]); }
    else if (e.key === 'Escape') { cerrar(); }
  });

  entrada.addEventListener('blur', () => setTimeout(cerrar, 150));
  lista.addEventListener('mousedown', e => e.preventDefault());   // que el clic no le saque el foco al campo
  lista.addEventListener('click', e => {
    const li = e.target.closest('li[data-i]');
    if (li) agregar(sugeridas[+li.dataset.i]);
  });

  async function sugerir(q) {
    const yo = ++pedidoSug;
    try {
      const r = await fetch(`/sugerencias?q=${encodeURIComponent(q)}`);
      if (!r.ok) throw new Error(r.status);
      const datos = await r.json();
      if (yo !== pedidoSug) return;              // llegó tarde: ya se escribió otra cosa
      mostrar(datos, q);
    } catch {
      if (yo === pedidoSug) mostrar(null, q);
    }
  }

  function mostrar(datos, q) {
    sugeridas = datos || [];
    marcada = sugeridas.length ? 0 : -1;
    lista.replaceChildren();
    if (!datos) {
      lista.append(fila('No se pudo buscar. Probá de nuevo en un momento.', 'sug__vacio'));
    } else if (!sugeridas.length) {
      lista.append(fila(`No hay productos con «${q}». Probá con menos letras o sin la marca.`, 'sug__vacio'));
    } else {
      const palabras = q.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').split(/\s+/).filter(Boolean);
      sugeridas.forEach((s, i) => {
        const li = document.createElement('li');
        li.id = `sug-${i}`;
        li.dataset.i = i;
        li.setAttribute('role', 'option');
        const nombre = document.createElement('span');
        nombre.append(...resaltar(s.descripcion, palabras));
        const meta = document.createElement('small');
        meta.textContent = [s.presentacion, `${s.cadenas} ${s.cadenas === 1 ? 'cadena' : 'cadenas'}`].filter(Boolean).join(' · ');
        const precio = document.createElement('span');
        precio.className = 'sug__precio';
        precio.textContent = `desde ${pesos(s.desde)}`;
        li.append(nombre, precio, meta);
        lista.append(li);
      });
    }
    abrir();
    marcar(marcada);
  }

  function fila(texto, clase) {
    const li = document.createElement('li');
    li.className = clase;
    li.textContent = texto;
    return li;
  }

  // Pone en negrita el comienzo de cada palabra que coincide con lo escrito.
  function resaltar(texto, palabras) {
    return texto.split(/(\s+)/).map(pedazo => {
      const llano = pedazo.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
      const p = palabras.find(w => llano.startsWith(w));
      if (!p) return document.createTextNode(pedazo);
      const b = document.createElement('b');
      b.textContent = pedazo.slice(0, p.length);
      const frag = document.createDocumentFragment();
      frag.append(b, pedazo.slice(p.length));
      return frag;
    });
  }

  function abrir() { lista.hidden = false; entrada.setAttribute('aria-expanded', 'true'); }
  function cerrar() { lista.hidden = true; entrada.setAttribute('aria-expanded', 'false'); entrada.removeAttribute('aria-activedescendant'); }
  function marcar(i) {
    marcada = i;
    lista.querySelectorAll('li[role="option"]').forEach((li, n) => li.setAttribute('aria-selected', String(n === i)));
    const li = lista.querySelector(`#sug-${i}`);
    if (li) { entrada.setAttribute('aria-activedescendant', li.id); li.scrollIntoView({ block: 'nearest' }); }
  }

  // --- la canasta --------------------------------------------------------------------------
  function agregar(s) {
    const ya = canasta.find(p => p.codigo === s.codigo);
    if (ya) ya.cantidad = Math.min(99, ya.cantidad + 1);
    else canasta.push({ codigo: s.codigo, descripcion: s.descripcion, presentacion: s.presentacion, cantidad: 1 });
    entrada.value = '';
    cerrar();
    dibujarLista();
    recalcular();
  }

  items.addEventListener('click', e => {
    const li = e.target.closest('li[data-codigo]');
    if (!li) return;
    const p = canasta.find(x => x.codigo === li.dataset.codigo);
    if (!p) return;
    if (e.target.closest('[data-mas]')) p.cantidad = Math.min(99, p.cantidad + 1);
    else if (e.target.closest('[data-menos]')) p.cantidad = Math.max(1, p.cantidad - 1);
    else if (e.target.closest('[data-quitar]')) canasta.splice(canasta.indexOf(p), 1);
    else return;
    dibujarLista(li.dataset.codigo);
    recalcular();
  });

  app.querySelectorAll('input[name="k"]').forEach(r => r.addEventListener('change', recalcular));

  function dibujarLista(enfocar) {
    items.replaceChildren(...canasta.map(p => {
      const li = document.createElement('li');
      li.className = 'item';
      li.dataset.codigo = p.codigo;
      li.innerHTML = `<span class="item__nombre"></span><span class="cant"><button type="button" data-menos>&minus;</button><output></output><button type="button" data-mas>+</button></span><button type="button" class="item__quitar" data-quitar>&times;</button>`;
      const nombre = li.querySelector('.item__nombre');
      nombre.textContent = p.descripcion;
      if (p.presentacion) { const s = document.createElement('small'); s.textContent = p.presentacion; nombre.append(s); }
      li.querySelector('output').textContent = p.cantidad;
      li.querySelector('[data-menos]').setAttribute('aria-label', `Uno menos de ${p.descripcion}`);
      li.querySelector('[data-mas]').setAttribute('aria-label', `Uno más de ${p.descripcion}`);
      li.querySelector('[data-quitar]').setAttribute('aria-label', `Quitar ${p.descripcion}`);
      return li;
    }));
    if (!canasta.length) items.append(fila('Tu lista está vacía: buscá un producto arriba.', 'items__vacio'));
    limpiar.hidden = !canasta.length;
    cuenta.textContent = `${canasta.length} ${canasta.length === 1 ? 'producto' : 'productos'}`;
    if (resumen) resumen.textContent = canasta.length === 1 ? 'Ver el producto de tu lista' : `Ver los ${canasta.length} productos de tu lista`;
    if (enfocar) {
      const boton = items.querySelector(`li[data-codigo="${CSS.escape(enfocar)}"] [data-mas]`);
      (boton || entrada).focus();
    }
  }

  // --- el cálculo --------------------------------------------------------------------------
  function recalcular() {
    clearTimeout(esperaOpt);
    esperaOpt = setTimeout(calcular, 250);
  }

  async function calcular() {
    const yo = ++pedidoOpt;
    const estado = resultado.querySelector('[data-estado]');
    if (!canasta.length) {
      resultado.replaceChildren(parrafo('Agregá productos a tu lista para ver dónde conviene comprarlos.', 'res__aviso'));
      cerca.limpiar();               // sin lista no hay mejor opción que marcar en el mapa
      return;
    }
    if (estado) estado.textContent = 'Calculando…';
    const k = +(app.querySelector('input[name="k"]:checked')?.value || 2);
    try {
      const r = await fetch('/optimizar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ productos: canasta.map(p => ({ codigo: p.codigo, cantidad: p.cantidad })), k, ...cerca.pedido() }),
      });
      const datos = await r.json();
      if (yo !== pedidoOpt) return;
      if (!r.ok) {
        // sin sucursales a 20 km: el mensaje depende de cómo se cargó la ubicación (lo arma el mapa)
        const delMapa = cerca.error(datos.detail);
        if (delMapa) return resultado.replaceChildren(parrafo(delMapa, 'res__aviso'));
        // un 400 explica qué cambiar (por ejemplo, usar más sucursales cercanas): no es "probá de nuevo"
        if (r.status === 400 && typeof datos.detail === 'string') return resultado.replaceChildren(parrafo(datos.detail, 'res__aviso'));
        throw new Error(typeof datos.detail === 'string' ? datos.detail : 'No se pudo calcular.');
      }
      dibujarResultado(datos);
      cerca.mostrar(datos);
    } catch (e) {
      if (yo !== pedidoOpt) return;
      const est = resultado.querySelector('[data-estado]');
      if (est) est.textContent = `${e.message || 'No se pudo calcular.'} Probá de nuevo en un momento.`;
    }
  }

  function dibujarResultado(d) {
    const m = d.mejor;
    const n = m.sucursales.length;
    const nombre = Object.fromEntries(m.sucursales.map(s => [s.id, s.nombre]));
    const total = parrafo(pesos(m.total), 'res__total');
    // cada sucursal con su color pastel (colores.js): el mismo en su nombre, en sus filas y en el mapa
    const sucursales = document.createElement('ul');
    sucursales.className = 'res__sucursales';
    for (const s of m.sucursales) {
      const li = document.createElement('li');
      li.style.background = colorDe(s.id).fondo;
      li.textContent = s.nombre;
      sucursales.append(li);
    }
    const tabla = document.createElement('table');
    tabla.className = 'res__tabla';
    tabla.innerHTML = '<thead><tr><th scope="col">Producto</th><th scope="col">Precio</th><th scope="col">Por kg, l o un</th><th scope="col">Subtotal</th></tr></thead><tbody></tbody>';
    const cuerpo = tabla.querySelector('tbody');
    for (const c of m.detalle) {
      const tr = document.createElement('tr');
      const celdas = c.sucursal
        ? [`${c.cantidad} x ${c.producto}`, pesos(c.precio), c.precio_por_unidad ? pesos(c.precio_por_unidad) : '-', pesos(c.subtotal)]
        : [`${c.cantidad} x ${c.producto}`, 'no lo tienen', '-', pesos(c.subtotal)];
      if (c.sucursal) {
        tr.style.background = colorDe(c.sucursal).fondo;
        tr.title = nombre[c.sucursal];        // el color ya dice dónde; el nombre, al pasar el mouse
      } else {
        tr.className = 'is-falta';
      }
      for (const v of celdas) { const td = document.createElement('td'); td.textContent = v; tr.append(td); }
      cuerpo.append(tr);
    }
    const ahorro = document.createElement('ul');
    ahorro.className = 'res__ahorro';
    const linea = (monto, texto) => { const li = document.createElement('li'); const b = document.createElement('b'); b.textContent = pesos(monto); li.append(b, ` ${texto}`); return li; };
    if (n > 1 || d.ahorro.vs_unica > 0) ahorro.append(linea(d.ahorro.vs_unica, 'menos que la mejor sucursal única'));
    ahorro.append(linea(d.ahorro.vs_promedio, 'menos que el promedio de las sucursales'));
    const partes = [total, sucursales, tabla, ahorro];
    if (d.cercanas.length) {
      const n = d.cercanas.length;
      const lejos = km(d.cercanas[n - 1].distancia_km);
      partes.splice(2, 0, parrafo(n === 1 ? `En tu sucursal más cercana, a ${lejos}.` : `En tus ${n} sucursales más cercanas, hasta ${lejos}.`, 'res__aviso'));
    }
    if (m.faltantes) partes.push(parrafo(`${m.faltantes} ${m.faltantes === 1 ? 'producto no está' : 'productos no están'} en estas sucursales: se suma su precio más caro en la zona.`, 'res__aviso'));
    if (d.no_encontrados.length) partes.push(parrafo(`No encontrados: ${d.no_encontrados.join(', ')}.`, 'res__aviso'));
    const estado = parrafo('', 'res__estado');
    estado.setAttribute('role', 'status');
    estado.dataset.estado = '';
    partes.push(estado);
    resultado.replaceChildren(...partes);
  }

  function parrafo(texto, clase) {
    const p = document.createElement('p');
    p.className = clase;
    p.textContent = texto;
    return p;
  }
}

// Distancia con un decimal, como la CLI: 5.73 -> "5,7 km".
function km(x) {
  return `${Number(x).toLocaleString('es-AR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} km`;
}

// Importe en formato argentino, como la CLI: 1234.5 -> "$1.234,50".
function pesos(x) {
  return '$' + Number(x).toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
