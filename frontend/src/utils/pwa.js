/**
 * InventAI/o — Reglas de la aplicación instalable (INV-70, docs/INV-70-requerimientos.md).
 *
 * Las comparten el service worker (src/sw.js) y la aplicación: qué respuestas del API se guardan para usar sin
 * conexión, cómo se separan por usuario y cuánto duran. Decisiones del usuario del 3-dic:
 *   - solo lo visitado del Dashboard y de Alertas por reglas, más el perfil y las sucursales (no «Con IA»);
 *   - 7 días, y todo se borra al cerrar sesión;
 *   - una persona nunca recibe lo guardado de otra.
 */

export const CACHE_DATOS = 'inventaio-datos-v1'
export const VENCE_SEGUNDOS = 7 * 24 * 60 * 60
export const ESPERA_RED_SEGUNDOS = 5
// El service worker la agrega a lo que responde desde lo guardado, con la fecha en que la respuesta llegó del servidor
export const CABECERA_GUARDADO = 'X-InventAIo-Guardado'
const PARAMETRO_USUARIO = '__usuario'

// La lista blanca: las consultas del Dashboard y de Alertas por reglas, el perfil y las sucursales del selector.
// Todo lo demás del API (Inventario, Reportes, Predicciones, Recomendaciones, la pestaña «Con IA», el login, la
// renovación de la sesión y Vera) va siempre por la red
export const RUTAS_GUARDADAS = new Set([
  '/api/auth/me',
  '/api/consulta/sucursales',
  '/api/reportes/kpis',
  '/api/reportes/tendencias',
  '/api/reportes/ventas/top-productos',
  '/api/consulta/inventario/resumen',
  '/api/alertas',
  '/api/alertas/resumen',
  '/api/consulta/categorias',
])

export function esRutaGuardada(pathname) {
  return RUTAS_GUARDADAS.has(pathname)
}

// El usuario del token de acceso («sub»), sin verificar la firma: solo separa lo guardado de cada persona, y el
// servidor es el que valida el token cuando hay conexión
export function usuarioDelToken(autorizacion) {
  const token = /^Bearer\s+(.+)$/i.exec(autorizacion ?? '')?.[1]
  const carga = token?.split('.')[1]
  if (!carga) return null
  try {
    const base64 = carga.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(carga.length / 4) * 4, '=')
    const sub = JSON.parse(atob(base64)).sub
    return sub === undefined || sub === null || sub === '' ? null : String(sub)
  } catch {
    return null
  }
}

// La clave con que se guarda una respuesta: su URL más el usuario. Otra persona en el mismo equipo pide la misma
// URL con otra clave, así que nunca la encuentra
export function claveConUsuario(url, usuario) {
  const u = new URL(url)
  u.searchParams.set(PARAMETRO_USUARIO, usuario)
  return u.href
}

// El mensaje con que la página le avisa al service worker que se cerró la sesión
export const MENSAJE_BORRAR = 'INVENTAIO_BORRAR_DATOS'

// Al cerrar sesión se borra todo lo guardado del API, de todos los usuarios de este equipo. También se avisa al
// service worker: una consulta que estaba en curso al cerrar la sesión ya no se guarda al llegar (sw.js)
export async function borrarDatosGuardados() {
  try {
    globalThis.navigator?.serviceWorker?.controller?.postMessage({ type: MENSAJE_BORRAR })
    await globalThis.caches?.delete(CACHE_DATOS)
  } catch {
    // Sin Cache Storage (navegador antiguo o modo privado) no hay nada que borrar
  }
}
