// Canasta Inteligente: el mapa de "Armá tu lista". Muestra las sucursales (GET /sucursales) y dónde
// está quien compra. La ubicación se propone con el GPS del navegador, tocando el mapa o arrastrando
// el punto, y recién cuenta al tocar "Confirmar ubicación": desde ahí los clics en el mapa ya no la
// mueven, hasta tocar "Cambiar ubicación". Con una ubicación confirmada, el cálculo se hace solo en
// sus N sucursales más cercanas: cuáles son lo decide el servidor (POST /optimizar devuelve
// "cercanas"); acá solo se pintan, con el nombre y el color de cada sucursal de la mejor opción.
// La ubicación no se guarda. Usa Leaflet (assets/vendor/leaflet, global L) y el mapa base de
// OpenStreetMap; sin conexión no se ven las calles, pero los puntos sí.

import { colorDe } from './colores.js';

const GRIS = '#9a9a9a';

export function iniciarCerca(raiz, alCambiar) {
  const nada = { pedido: () => ({}), mostrar() {}, error: () => false, limpiar() {} };
  if (!raiz || !window.L) return nada;

  const caja = raiz.querySelector('[data-mapa]');
  const ubicarme = raiz.querySelector('[data-ubicarme]');
  const confirmar = raiz.querySelector('[data-confirmar]');
  const todas = raiz.querySelector('[data-todas]');
  const entrada = raiz.querySelector('#cercanas');
  const estado = raiz.querySelector('[data-cerca-estado]');
  const inicial = estado.textContent;
  const acento = getComputedStyle(document.documentElement).getPropertyValue('--p-action').trim() || '#1f6b3a';

  // la rueda del mouse hace zoom cuando el puntero está sobre el mapa
  const mapa = L.map(caja, { scrollWheelZoom: true, zoomControl: true }).setView([-38.0055, -57.5426], 12);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(mapa);

  // si el recuadro cambia de tamaño (girar el teléfono, pasar a dos columnas), Leaflet tiene que
  // volver a medirlo; si no, quedan partes del mapa sin dibujar
  if (window.ResizeObserver) new ResizeObserver(() => mapa.invalidateSize()).observe(caja);

  const puntos = new Map();      // id -> { p: circleMarker, etiqueta }
  const limites = [];            // las coordenadas de todas las sucursales, para encuadrarlas
  let yo = null;                 // el marcador de quien compra
  let confirmada = null;         // la ubicación confirmada (la que se manda a /optimizar), o null
  let editando = true;           // si los clics y el arrastre mueven el punto
  let origen = null;             // 'gps' o 'mapa': cómo se cargó (cambia el mensaje de error)
  let pintado = [[], []];        // lo último que se pintó: las cercanas y las de la mejor opción

  fetch('/sucursales').then(r => (r.ok ? r.json() : Promise.reject(r.status))).then(d => {
    for (const s of d.sucursales) {
      const etiqueta = escapar(s.nombre) + (s.direccion ? `<br><small>${escapar(s.direccion)}</small>` : '');
      const p = L.circleMarker([s.lat, s.lon], { radius: 6, weight: 1.5, color: '#ffffff', fillColor: GRIS, fillOpacity: 1 })
        .bindTooltip(etiqueta).addTo(mapa);
      puntos.set(s.id, { p, etiqueta });
      limites.push([s.lat, s.lon]);
    }
    if (limites.length) mapa.fitBounds(limites, { padding: [24, 24] });
    entrada.max = String(Math.max(1, d.sucursales.length));
    pintar(...pintado);              // si el primer resultado llegó antes que los puntos
  }).catch(() => decir('No se pudieron cargar las sucursales del mapa. Probá de nuevo en un momento.'));

  // --- la ubicación -------------------------------------------------------------------------
  mapa.on('click', e => {
    if (editando) proponer(e.latlng, 'mapa');
    else decir('Tu ubicación ya está confirmada. Para moverla, tocá «Cambiar ubicación».');
  });

  ubicarme.addEventListener('click', () => {
    if (!navigator.geolocation) return decir('Tu navegador no da tu ubicación. Tocá el mapa para marcar dónde estás.');
    decir('Buscando tu ubicación…');
    navigator.geolocation.getCurrentPosition(
      p => { editar(true); proponer(L.latLng(p.coords.latitude, p.coords.longitude), 'gps', true); },
      () => decir('No pudimos ubicarte. Tocá el mapa para marcar dónde estás.'),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
  });

  confirmar.addEventListener('click', () => {
    if (!editando) {                       // "Cambiar ubicación": se vuelve a poder mover el punto
      editar(true);
      decir('Tocá el mapa o arrastrá el punto, y confirmá la nueva ubicación.');
      return;
    }
    if (!yo) return;
    confirmada = yo.getLatLng();
    editar(false);
    todas.hidden = false;
    decir('Calculando con las sucursales más cercanas…');
    alCambiar();
  });

  todas.addEventListener('click', () => {
    if (yo) { yo.remove(); yo = null; }
    confirmada = null;
    origen = null;
    editar(true);
    todas.hidden = true;
    decir(inicial);
    pintar([], []);
    if (limites.length) mapa.fitBounds(limites, { padding: [24, 24] });
    alCambiar();
  });

  entrada.addEventListener('change', () => {
    const n = Math.round(+entrada.value);
    const max = +entrada.max || 1;
    entrada.value = String(Math.min(max, Math.max(1, Number.isFinite(n) ? n : 1)));
    if (confirmada) alCambiar();
  });

  // Pone (o mueve) el punto donde se propone la ubicación; todavía no se calcula nada.
  function proponer(latlng, como, centrar = false) {
    origen = como;
    if (!yo) {
      const icono = L.divIcon({ className: 'cerca__yo', iconSize: [22, 22], iconAnchor: [11, 11] });
      yo = L.marker(latlng, { icon: icono, draggable: true, keyboard: false, title: 'Tu ubicación', zIndexOffset: 1000 }).addTo(mapa);
      yo.on('dragend', () => { origen = 'mapa'; pedirConfirmacion(); });
    } else {
      yo.setLatLng(latlng);
    }
    if (centrar) mapa.setView(latlng, Math.max(mapa.getZoom(), 13));
    pedirConfirmacion();
  }

  function pedirConfirmacion() {
    confirmar.disabled = false;
    decir('¿Es acá? Confirmá tu ubicación para comparar en las sucursales más cercanas.');
  }

  // Con `si`, el punto se puede mover (con clics y arrastrándolo) y el botón dice "Confirmar
  // ubicación"; si no, queda fijo y el botón dice "Cambiar ubicación".
  function editar(si) {
    editando = si;
    confirmar.textContent = si ? 'Confirmar ubicación' : 'Cambiar ubicación';
    confirmar.classList.toggle('btn--primary', si);
    confirmar.classList.toggle('btn--secondary', !si);
    confirmar.disabled = si && !yo;
    if (yo) {
      if (si) yo.dragging.enable(); else yo.dragging.disable();
      yo.getElement()?.classList.toggle('is-fija', !si);
    }
    caja.classList.toggle('is-editando', si);
  }

  // --- lo que devuelve el servidor ----------------------------------------------------------
  function mostrar(d) {
    const cercanas = (d.cercanas || []).map(c => c.id);
    pintar(cercanas, d.mejor.sucursales);
    if (!confirmada || editando) return;    // mientras se elige otra ubicación, no se pisa el aviso
    const n = cercanas.length;
    const lejos = n ? d.cercanas[n - 1].distancia_km : 0;
    decir(`Comparando en ${n === 1 ? `tu sucursal más cercana, a ${km(lejos)}` : `tus ${n} sucursales más cercanas, hasta ${km(lejos)}`}. Para moverte, tocá «Cambiar ubicación».`);
  }

  // /optimizar respondió con un error: el mapa deja de resaltar sucursales. Si es que no hay ninguna a
  // 20 km, devuelve el mensaje para el resultado (según cómo se cargó la ubicación); si no, false.
  function error(detalle) {
    pintar([], []);
    if (!detalle || detalle.codigo !== 'sin_sucursales_cerca') return false;
    const texto = origen === 'gps'
      ? 'Tu navegador te ubicó a más de 20 km de cualquier sucursal (en una computadora suele ubicarte por internet). Tocá «Cambiar ubicación» y marcá dónde estás en el mapa.'
      : 'No hay sucursales a menos de 20 km de donde marcaste.';
    decir(texto);
    return texto;
  }

  // Las cercanas en verde, el resto en gris (más claro si hay cercanas); las de la mejor opción con
  // su color y su nombre, como en el resultado.
  function pintar(cercanas, mejores) {
    pintado = [cercanas, mejores];
    const resaltadas = new Set(cercanas);
    const elegidas = new Map(mejores.map(s => [s.id, s.nombre]));
    for (const [id, { p, etiqueta }] of puntos) {
      p.unbindTooltip();
      if (elegidas.has(id)) {
        const { fondo, borde } = colorDe(id);
        p.setStyle({ fillColor: fondo, color: borde, weight: 2.5, fillOpacity: 1 });
        p.setRadius(9);
        p.bindTooltip(`<span class="cerca__nombre" style="background:${fondo};border-color:${borde}">${escapar(elegidas.get(id))}</span>`,
          { permanent: true, direction: 'top', offset: [0, -8], className: 'cerca__etiqueta' });
        p.bringToFront();
        continue;
      }
      const cerca = !resaltadas.size || resaltadas.has(id);
      p.setStyle({ fillColor: resaltadas.has(id) ? acento : GRIS, color: '#ffffff', weight: 1.5, fillOpacity: cerca ? 1 : 0.35 });
      p.setRadius(6);
      p.bindTooltip(etiqueta);
    }
  }

  function pedido() {
    if (!confirmada) return {};
    return { cerca: { lat: +confirmada.lat.toFixed(6), lon: +confirmada.lng.toFixed(6) }, cercanas: +entrada.value || 1 };
  }

  function decir(texto) { estado.textContent = texto; }

  // La lista quedó vacía: no hay mejor opción que mostrar (la ubicación queda como está).
  function limpiar() { pintar([], []); }

  editar(true);
  return { pedido, mostrar, error, limpiar };
}

function km(x) {
  return `${Number(x).toLocaleString('es-AR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} km`;
}

function escapar(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
