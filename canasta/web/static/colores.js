// Canasta Inteligente: un color pastel por sucursal, el mismo en el resultado (nombre y filas de la
// tabla) y en el mapa. El primer tono es al azar en cada carga de la página; los siguientes se
// separan por el ángulo áureo (137,5°), así dos sucursales de una misma opción nunca salen casi
// iguales. Cada sucursal guarda su color mientras dure la página: no cambia al recalcular.

const BASE = Math.random() * 360;
const ANGULO_AUREO = 137.508;
const asignados = new Map();   // id de sucursal -> { fondo, borde }

export function colorDe(id) {
  if (!asignados.has(id)) {
    const h = Math.round((BASE + asignados.size * ANGULO_AUREO) % 360);
    // fondo pastel para filas y etiquetas (el texto negro se lee bien encima); borde más oscuro
    // para el punto del mapa
    asignados.set(id, { fondo: `hsl(${h} 80% 87%)`, borde: `hsl(${h} 45% 38%)` });
  }
  return asignados.get(id);
}
