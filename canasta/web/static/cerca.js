// Canasta Inteligente: el mapa de "Armá tu lista". Muestra las sucursales (GET /sucursales) y dónde
// está quien compra (el GPS del navegador, un clic en el mapa o arrastrando el marcador). Con una
// ubicación, el cálculo se hace solo en sus N sucursales más cercanas: cuáles son lo decide el
// servidor (POST /optimizar devuelve "cercanas"); acá solo se pintan. La ubicación no se guarda.
// Usa Leaflet (assets/vendor/leaflet, global L) y el mapa base de OpenStreetMap; sin conexión no se
// ven las calles, pero los puntos sí.

const GRIS = '#9a9a9a';

export function iniciarCerca(raiz, alCambiar) {
  const nada = { pedido: () => ({}), mostrar() {}, error: () => false };
  if (!raiz || !window.L) return nada;

  const caja = raiz.querySelector('[data-mapa]');
  const ubicarme = raiz.querySelector('[data-ubicarme]');
  const todas = raiz.querySelector('[data-todas]');
  const entrada = raiz.querySelector('#cercanas');
  const estado = raiz.querySelector('[data-cerca-estado]');
  const inicial = estado.textContent;
  const acento = getComputedStyle(document.documentElement).getPropertyValue('--p-action').trim() || '#1f6b3a';

  const mapa = L.map(caja, { scrollWheelZoom: false, zoomControl: true }).setView([-38.0055, -57.5426], 12);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(mapa);

  // si el recuadro cambia de tamaño (girar el teléfono, pasar a dos columnas), Leaflet tiene que
  // volver a medirlo; si no, quedan partes del mapa sin dibujar
  if (window.ResizeObserver) new ResizeObserver(() => mapa.invalidateSize()).observe(caja);

  const puntos = new Map();      // id -> { p: circleMarker, etiqueta }
  let yo = null;                 // el marcador de quien compra
  let origen = null;             // 'gps' o 'mapa': cómo se cargó la ubicación (cambia el mensaje de error)

  const limites = [];            // las coordenadas de todas las sucursales, para encuadrarlas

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
  }).catch(() => decir('No se pudieron cargar las sucursales del mapa. Probá de nuevo en un momento.'));

  // --- la ubicación -------------------------------------------------------------------------
  mapa.on('click', e => ubicar(e.latlng, 'mapa'));

  ubicarme.addEventListener('click', () => {
    if (!navigator.geolocation) return decir('Tu navegador no da tu ubicación. Tocá el mapa para marcar dónde estás.');
    decir('Buscando tu ubicación…');
    navigator.geolocation.getCurrentPosition(
      p => ubicar(L.latLng(p.coords.latitude, p.coords.longitude), 'gps', true),
      () => decir('No pudimos ubicarte. Tocá el mapa para marcar dónde estás.'),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
  });

  todas.addEventListener('click', () => {
    if (yo) { yo.remove(); yo = null; }
    origen = null;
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
    if (yo) alCambiar();
  });

  function ubicar(latlng, como, centrar = false) {
    origen = como;
    if (!yo) {
      const icono = L.divIcon({ className: 'cerca__yo', iconSize: [22, 22], iconAnchor: [11, 11] });
      yo = L.marker(latlng, { icon: icono, draggable: true, keyboard: false, title: 'Tu ubicación', zIndexOffset: 1000 }).addTo(mapa);
      yo.on('dragend', () => { origen = 'mapa'; alCambiar(); });
    } else {
      yo.setLatLng(latlng);
    }
    if (centrar) mapa.setView(latlng, Math.max(mapa.getZoom(), 13));
    todas.hidden = false;
    decir('Calculando con las sucursales más cercanas…');
    alCambiar();
  }

  // --- lo que devuelve el servidor ----------------------------------------------------------
  function mostrar(d) {
    const cercanas = (d.cercanas || []).map(c => c.id);
    pintar(cercanas, d.mejor.sucursales.map(s => s.id));
    if (!yo) return;
    const n = cercanas.length;
    const lejos = n ? d.cercanas[n - 1].distancia_km : 0;
    decir(`Comparando en ${n === 1 ? `tu sucursal más cercana, a ${km(lejos)}` : `tus ${n} sucursales más cercanas, hasta ${km(lejos)}`}. Arrastrá el punto o tocá el mapa para cambiar tu ubicación.`);
  }

  // /optimizar respondió con un error: el mapa deja de resaltar sucursales. Si es que no hay ninguna a
  // 20 km, devuelve el mensaje para el resultado (según cómo se cargó la ubicación); si no, false.
  function error(detalle) {
    pintar([], []);
    if (!detalle || detalle.codigo !== 'sin_sucursales_cerca') return false;
    const texto = origen === 'gps'
      ? 'Tu navegador te ubicó a más de 20 km de cualquier sucursal (en una computadora suele ubicarte por internet). Marcá dónde estás tocando el mapa.'
      : 'No hay sucursales a menos de 20 km de donde marcaste.';
    decir(texto);
    return texto;
  }

  function pintar(cercanas, mejores) {
    const resaltadas = new Set(cercanas);
    const numero = new Map(mejores.map((id, i) => [id, i + 1]));
    for (const [id, { p, etiqueta }] of puntos) {
      const cerca = !resaltadas.size || resaltadas.has(id);
      p.setStyle({ fillColor: resaltadas.has(id) ? acento : GRIS, fillOpacity: cerca ? 1 : 0.35 });
      p.setRadius(numero.has(id) ? 10 : 6);
      p.unbindTooltip();
      if (numero.has(id)) {
        // la sucursal de la mejor opción lleva su número, como en la tabla del resultado
        p.bindTooltip(String(numero.get(id)), { permanent: true, direction: 'center', className: 'cerca__numero' });
        p.bringToFront();
      } else {
        p.bindTooltip(etiqueta);
      }
    }
  }

  function pedido() {
    if (!yo) return {};
    const { lat, lng } = yo.getLatLng();
    return { cerca: { lat: +lat.toFixed(6), lon: +lng.toFixed(6) }, cercanas: +entrada.value || 1 };
  }

  function decir(texto) { estado.textContent = texto; }

  return { pedido, mostrar, error };
}

function km(x) {
  return `${Number(x).toLocaleString('es-AR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} km`;
}

function escapar(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
