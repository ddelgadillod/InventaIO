/**
 * InventAI/o — Notificaciones push en el navegador (INV-71, docs/INV-71-requerimientos.md).
 *
 * Lo que necesitan Mi cuenta (activar y desactivar en este dispositivo), el cierre de sesión (este dispositivo deja de
 * recibir las notificaciones de esa persona) y el service worker (qué se muestra y qué abre el toque).
 */

// Lo que manda el Core API: { titulo, cuerpo, enlace, etiqueta } (push/servicio.py)
const ICONO = '/icon-192.png'
const TITULO = 'InventAI/o'

export function soportaPush(g = globalThis) {
  return Boolean(g.navigator?.serviceWorker && g.PushManager && g.Notification)
}

// En iPhone y iPad, Web Push solo funciona con la aplicación instalada en la pantalla de inicio (iOS 16.4 o posterior)
export function esIosSinInstalar(g = globalThis) {
  const nav = g.navigator ?? {}
  const ios = /iPad|iPhone|iPod/.test(nav.userAgent ?? '')
    || (nav.platform === 'MacIntel' && nav.maxTouchPoints > 1)        // el iPad se presenta como Mac
  const instalada = nav.standalone === true || g.matchMedia?.('(display-mode: standalone)')?.matches === true
  return ios && !instalada
}

// La clave pública VAPID (base64url) como la pide pushManager.subscribe
export function claveABytes(base64url) {
  const base64 = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')
  return Uint8Array.from(atob(base64), c => c.charCodeAt(0))
}

// Solo páginas de la aplicación: un enlace raro abre el inicio
export function enlaceSeguro(enlace) {
  return typeof enlace === 'string' && enlace.startsWith('/') && !enlace.startsWith('//') && !enlace.includes('\\')
    ? enlace : '/'
}

// El texto del push → título y opciones de showNotification. El resumen reemplaza al del día anterior (misma etiqueta);
// los recordatorios se acumulan
export function notificacionDe(datos) {
  let d = datos
  if (typeof d === 'string') {
    try { d = JSON.parse(d) } catch { d = { cuerpo: d } }
  }
  d = d && typeof d === 'object' ? d : {}
  const resumen = d.etiqueta === 'resumen-alertas'
  return {
    titulo: typeof d.titulo === 'string' && d.titulo.trim() ? d.titulo : TITULO,
    opciones: {
      body: typeof d.cuerpo === 'string' ? d.cuerpo : '',
      icon: ICONO,
      data: { enlace: enlaceSeguro(d.enlace) },
      ...(resumen ? { tag: d.etiqueta, renotify: true } : {}),
    },
  }
}

// La suscripción de este navegador, o null (sin soporte, sin service worker listo o sin suscripción)
export async function suscripcionActual(g = globalThis) {
  if (!soportaPush(g)) return null
  try {
    const registro = await g.navigator.serviceWorker.getRegistration()
    return (await registro?.pushManager.getSubscription()) ?? null
  } catch {
    return null
  }
}
