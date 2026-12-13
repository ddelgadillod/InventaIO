/**
 * INV-71 — Un navegador con push simulado para las pruebas: service worker, PushManager y el permiso de
 * notificaciones. `quitarPush()` deja jsdom como estaba (sin nada de eso).
 */
import { vi } from 'vitest'

export const CLAVE = 'BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U'

function bytes(base64url) {
  const b = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')
  return Uint8Array.from(atob(b), c => c.charCodeAt(0)).buffer
}

export function suscripcionFalsa(endpoint = 'https://fcm.googleapis.com/fcm/send/celular', clave = CLAVE) {
  const s = {
    endpoint,
    options: { applicationServerKey: bytes(clave), userVisibleOnly: true },
    toJSON: () => ({ endpoint, expirationTime: null, keys: { p256dh: 'BPclave', auth: 'secreto' } }),
    unsubscribe: vi.fn(async () => { navegador.suscripcion = null; return true }),
  }
  return s
}

const navegador = { suscripcion: null }

export function simularPush({ permiso = 'default', respuestaPermiso = 'granted', suscripcion = null,
  fallaSuscribir = false } = {}) {
  navegador.suscripcion = suscripcion
  const pushManager = {
    getSubscription: vi.fn(async () => navegador.suscripcion),
    subscribe: vi.fn(async ({ applicationServerKey }) => {
      if (fallaSuscribir) throw new DOMException('push service error', 'AbortError')
      navegador.suscripcion = suscripcionFalsa()
      navegador.suscripcion.claveUsada = applicationServerKey
      return navegador.suscripcion
    }),
  }
  const registro = { pushManager }
  const notificacion = {
    permission: permiso,
    requestPermission: vi.fn(async () => { notificacion.permission = respuestaPermiso; return respuestaPermiso }),
  }
  vi.stubGlobal('PushManager', function PushManager() {})
  vi.stubGlobal('Notification', notificacion)
  Object.defineProperty(window.navigator, 'serviceWorker', {
    configurable: true,
    value: { getRegistration: vi.fn(async () => registro), ready: Promise.resolve(registro) },
  })
  return { pushManager, notificacion, navegador }
}

export function quitarPush() {
  delete window.navigator.serviceWorker
  navegador.suscripcion = null
}
