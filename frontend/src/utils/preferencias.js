/**
 * InventAI/o — Preferencias de cada persona en este navegador (INV-39, H2)
 * Por ahora, la página de inicio. Viven en localStorage, por usuario: no viajan al servidor ni a otros equipos, y si
 * el navegador no deja guardar (modo privado, almacenamiento lleno) se usa el inicio del rol.
 */
const clave = id => `inventaio.inicio.${id}`

export function leerInicio(idUsuario) {
  if (idUsuario == null) return null
  try {
    return window.localStorage.getItem(clave(idUsuario))
  } catch {
    return null
  }
}

export function guardarInicio(idUsuario, ruta) {
  if (idUsuario == null) return false
  try {
    if (ruta) window.localStorage.setItem(clave(idUsuario), ruta)
    else window.localStorage.removeItem(clave(idUsuario))
    return true
  } catch {
    return false
  }
}
