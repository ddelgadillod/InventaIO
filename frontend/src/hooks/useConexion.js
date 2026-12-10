import { useSyncExternalStore } from 'react'

/**
 * El estado de la conexión (INV-70): si el navegador tiene red y si lo que se muestra salió de lo guardado.
 *
 *   const { enLinea, guardadoEl } = useConexion()
 *
 * `guardadoEl` es la fecha HTTP en que llegó del servidor la última respuesta servida desde lo guardado (la cabecera
 * que agrega el service worker), o null si la última llegó de la red. client.js la informa con `informarRespuesta`.
 */

let guardadoEl = null
const oyentes = new Set()

function avisar() {
  oyentes.forEach(oyente => oyente())
}

export function informarRespuesta(guardado) {
  const nuevo = guardado || null
  if (nuevo === guardadoEl) return
  guardadoEl = nuevo
  avisar()
}

function suscribir(oyente) {
  oyentes.add(oyente)
  window.addEventListener('online', oyente)
  window.addEventListener('offline', oyente)
  return () => {
    oyentes.delete(oyente)
    window.removeEventListener('online', oyente)
    window.removeEventListener('offline', oyente)
  }
}

const enLineaAhora = () => globalThis.navigator?.onLine !== false

let ultimo = { enLinea: true, guardadoEl: null }
function estado() {
  const enLinea = enLineaAhora()
  if (ultimo.enLinea !== enLinea || ultimo.guardadoEl !== guardadoEl) ultimo = { enLinea, guardadoEl }
  return ultimo
}

export default function useConexion() {
  return useSyncExternalStore(suscribir, estado, estado)
}

// Para las pruebas
export function reiniciarConexion() {
  guardadoEl = null
  ultimo = { enLinea: true, guardadoEl: null }
}
