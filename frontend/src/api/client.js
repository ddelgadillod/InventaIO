/**
 * InventAI/o — Cliente del Core API
 * Tokens, refresh, errores con código HTTP (ApiError), timeout y cancelación
 * (INV-26 fix, A2.1–A2.3). Cada función tiene su consumidor en la matriz de
 * frontend/README.md: no se agregan funciones sin una pantalla que las use.
 *
 * Todas aceptan como último argumento las opciones de la consulta:
 *   signal    cancela la petición (lo usa useConsulta)
 *   timeoutMs la corta al vencer y lanza ApiError con `timeout`
 *   clave     una petición nueva con la misma clave cancela la anterior
 */

import { informarRespuesta } from '../hooks/useConexion'
import { CABECERA_GUARDADO, borrarDatosGuardados } from '../utils/pwa'
import { suscripcionActual } from '../utils/push'

const BASE = '/api'

// Más que los 120 s del Core API hacia ml_service, para recibir su 504 (G4)
export const TIMEOUT_ML_MS = 130_000

export class ApiError extends Error {
  constructor(status, detail, { cancelada = false, timeout = false } = {}) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.cancelada = cancelada
    this.timeout = timeout
  }
}

// El detail de un 422 de validación es una lista: se convierte en texto
export function textoDetalle(detail, status) {
  if (Array.isArray(detail)) {
    return detail
      .map(e => {
        const campo = (e.loc || []).filter(p => !['body', 'query', 'path'].includes(p)).join('.')
        return campo ? `${campo}: ${e.msg}` : e.msg
      })
      .join('; ')
  }
  if (typeof detail === 'string' && detail) return detail
  return `Error ${status}`
}

// ── Token storage ──────────────────────────────────
export function getTokens() {
  return {
    access: localStorage.getItem('access_token'),
    refresh: localStorage.getItem('refresh_token'),
  }
}

export function setTokens(access, refresh) {
  localStorage.setItem('access_token', access)
  localStorage.setItem('refresh_token', refresh)
}

export function clearTokens() {
  localStorage.removeItem('access_token')
  localStorage.removeItem('refresh_token')
}

// ── Core fetch wrapper ─────────────────────────────
const enCurso = new Map() // clave → AbortController de la petición vigente

async function apiFetch(path, opciones = {}) {
  const { timeoutMs, clave, signal, _reintento, ...init } = opciones
  const controller = new AbortController()
  if (clave) {
    enCurso.get(clave)?.abort()
    enCurso.set(clave, controller)
  }
  const alCancelar = () => controller.abort()
  if (signal?.aborted) controller.abort()
  signal?.addEventListener('abort', alCancelar)
  let vencio = false
  const timer = timeoutMs
    ? setTimeout(() => { vencio = true; controller.abort() }, timeoutMs)
    : null

  const { access } = getTokens()
  const headers = { ...init.headers }
  if (access) headers.Authorization = `Bearer ${access}`
  // Un cuerpo que es función se arma al enviar: al repetir tras renovar, lleva los tokens nuevos (logout)
  let body = typeof init.body === 'function' ? init.body() : init.body
  if (body && typeof body === 'object') {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(body)
  }

  let res, datos
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers, body, signal: controller.signal })
    if (res.status !== 401) datos = await res.json().catch(() => ({}))
  } catch {
    if (vencio) {
      throw new ApiError(0, `La consulta tardó más de ${Math.round(timeoutMs / 1000)} s`, { timeout: true })
    }
    if (controller.signal.aborted) throw new ApiError(0, 'Consulta cancelada', { cancelada: true })
    throw new ApiError(0, 'No hay conexión con el servidor')
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', alCancelar)
    if (clave && enCurso.get(clave) === controller) enCurso.delete(clave)
  }

  // INV-70: la respuesta salió de lo guardado por el service worker (sin conexión o con la red lenta)
  if (res.ok) informarRespuesta(res.headers?.get?.(CABECERA_GUARDADO))

  // Token vencido → se intenta renovar una vez
  if (res.status === 401) {
    if (!_reintento && (await tryRefresh(access))) {
      return apiFetch(path, { ...opciones, _reintento: true })
    }
    clearTokens()
    window.location.href = '/login'
    throw new ApiError(401, 'Sesión expirada')
  }

  if (!res.ok) throw new ApiError(res.status, textoDetalle(datos?.detail, res.status))
  return datos
}

// INV-41 (D3): el Core API acepta cada refresh token una sola vez. Al vencer el token de acceso, las consultas de
// esta pestaña que reciben 401 juntas comparten una sola renovación, y entre pestañas pasa una a la vez (Web Locks).
// Si el token de acceso guardado ya no es el que recibió el 401, otra consulta u otra pestaña ya renovó: se usa ese
// sin llamar al servidor
const CANDADO_RENOVACION = 'inventaio-renovar-sesion'
let renovacion = null

export function tryRefresh(accessVencido = getTokens().access) {
  renovacion ??= conCandado(() => renovar(accessVencido)).finally(() => { renovacion = null })
  return renovacion
}

function conCandado(fn) {
  const locks = globalThis.navigator?.locks
  return locks?.request ? locks.request(CANDADO_RENOVACION, fn) : fn()
}

async function renovar(accessVencido) {
  const { access, refresh } = getTokens()
  if (access && access !== accessVencido) return true
  if (!refresh) return false

  try {
    const res = await fetch(`${BASE}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refresh }),
    })
    if (!res.ok) return false
    const data = await res.json()
    setTokens(data.access_token, data.refresh_token)
    return true
  } catch {
    return false
  }
}

// ── Helpers ────────────────────────────────────────
function buildQS(params) {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    // Una lista repite el parámetro (filtros de varios valores, INV-28 V13); vacía, no se manda
    if (Array.isArray(v)) v.forEach(x => qs.append(k, x))
    else if (v !== null && v !== undefined && v !== '') qs.set(k, v)
  })
  const s = qs.toString()
  return s ? `?${s}` : ''
}

// useConsulta pasa siempre `timeoutMs`, aunque sea undefined: sin un valor propio, las de ML esperan 130 s
const conTimeoutML = (op = {}) => ({ ...op, timeoutMs: op.timeoutMs ?? TIMEOUT_ML_MS })

// ── Auth ───────────────────────────────────────────
export async function login(email, password) {
  let res
  try {
    res = await fetch(`${BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    })
  } catch {
    throw new ApiError(0, 'No hay conexión con el servidor')
  }
  if (!res.ok) {
    // Sin detail (por ejemplo, el 502 del proxy con el Core API caído) no son las credenciales.
    // Un correo que el navegador acepta pero la API no ("a@b", sin punto) trae el 422 de Pydantic en inglés
    const err = await res.json().catch(() => ({}))
    let mensaje = textoDetalle(err.detail, res.status)
    if (res.status === 401 && !err.detail) mensaje = 'Credenciales inválidas'
    if (res.status === 422 && Array.isArray(err.detail) && err.detail.some(e => e.loc?.includes('email'))) {
      mensaje = 'El correo electrónico no es válido'
    }
    throw new ApiError(res.status, mensaje)
  }
  const data = await res.json()
  setTokens(data.access_token, data.refresh_token)
  return data
}

export async function logout() {
  // INV-71: este dispositivo deja de recibir las notificaciones de esta persona (antes de cerrar: necesita el token)
  await olvidarPushDelDispositivo()
  try {
    // El refresh token se lee al enviar: si el token de acceso venció, la renovación cambia los dos antes de repetir
    await apiFetch('/auth/logout', {
      method: 'POST',
      body: () => ({ refresh_token: getTokens().refresh }),
    })
  } catch { /* la sesión se cierra igual */ }
  clearTokens()
  // INV-70: lo guardado para usar sin conexión no sobrevive a la sesión
  await borrarDatosGuardados()
}

export function getProfile(op) {
  return apiFetch('/auth/me', op)
}

// INV-39 (H2, «Mi cuenta»): solo el nombre; devuelve el perfil actualizado
export function actualizarPerfil(nombre, op) {
  return apiFetch('/auth/me', { ...op, method: 'PATCH', body: { nombre } })
}

// ── Panel de usuarios del gerente (INV-39, H4a) ──
export function listarUsuarios(op) {
  return apiFetch('/admin/usuarios', op)
}

export function crearUsuario(datos, op) {
  return apiFetch('/admin/usuarios', { ...op, method: 'POST', body: datos })
}

export function editarUsuario(id, cambios, op) {
  return apiFetch(`/admin/usuarios/${id}`, { ...op, method: 'PATCH', body: cambios })
}

// accion: 'desactivar', 'activar' o 'restablecer-clave'
export function accionUsuario(id, accion, op) {
  return apiFetch(`/admin/usuarios/${id}/${accion}`, { ...op, method: 'POST' })
}

export function getAuditoriaUsuarios(limite = 20, op) {
  return apiFetch(`/admin/auditoria${buildQS({ limite })}`, op)
}

// ── Recordatorios y notificaciones (INV-39, H4b) ──
export function enviarRecordatorio(datos, op) {
  return apiFetch('/admin/recordatorios', { ...op, method: 'POST', body: datos })
}

export function getNotificaciones(op) {
  return apiFetch('/notificaciones', op)
}

export function marcarNotificacion(id, op) {
  return apiFetch(`/notificaciones/${id}/leida`, { ...op, method: 'POST' })
}

export function marcarTodasNotificaciones(op) {
  return apiFetch('/notificaciones/leidas', { ...op, method: 'POST' })
}

// ── Notificaciones push (INV-71) ──
// La clave pública VAPID para suscribirse; 503 si el ambiente no tiene push
export function getClavePush(op) {
  return apiFetch('/push/clave', op)
}

// Cuántos dispositivos del usuario reciben notificaciones
export function getDispositivosPush(op) {
  return apiFetch('/push/suscripciones', op)
}

// La suscripción del navegador (PushSubscription.toJSON()); la misma dirección se actualiza
export function suscribirPush(suscripcion, op) {
  return apiFetch('/push/suscripciones', { ...op, method: 'POST', body: suscripcion })
}

export function bajaPush(endpoint, op) {
  return apiFetch('/push/suscripciones', { ...op, method: 'DELETE', body: { endpoint } })
}

// Al cerrar sesión: se borra la suscripción en el servidor y en el navegador. Si el servidor no responde, la del
// navegador se borra igual: el servicio de push dirá que venció y el Core API la quitará en el próximo envío
async function olvidarPushDelDispositivo() {
  const suscripcion = await suscripcionActual()
  if (!suscripcion) return
  try { await bajaPush(suscripcion.endpoint, { timeoutMs: 5000 }) } catch { /* se borra del navegador igual */ }
  try { await suscripcion.unsubscribe() } catch { /* no hay más que hacer */ }
}

export function cambiarPassword(actual, nueva, op) {
  return apiFetch('/auth/password', {
    ...op,
    method: 'PATCH',
    body: { current_password: actual, new_password: nueva },
  })
}

// ── Catálogos ──────────────────────────────────────
export function getSucursales(op) {
  return apiFetch('/consulta/sucursales', op)
}

export function getCategorias(op) {
  return apiFetch('/consulta/categorias', op)
}

// INV-26: buscador de productos de la vista de predicciones
export function getProductos({ busqueda, categoria, page, pageSize } = {}, op) {
  return apiFetch(`/consulta/productos${buildQS({ busqueda, categoria, page, page_size: pageSize })}`, op)
}

export function getProducto(idProducto, op) {
  return apiFetch(`/consulta/productos/${idProducto}`, op)
}

// INV-26: histórico en ventanas de 15 días hábiles (A1)
export function getVentasProducto(idProducto, { sucursalId, ventanas } = {}, op) {
  return apiFetch(
    `/consulta/productos/${idProducto}/ventas${buildQS({ sucursal_id: sucursalId, ventanas })}`, op)
}

// ── Dashboard / Reportes ───────────────────────────
export function getKPIs(sucursalId = null, op) {
  return apiFetch(`/reportes/kpis${buildQS({ sucursal_id: sucursalId })}`, op)
}

// Dashboard: { dias: 30, sucursalId }; Reportes: con fechas, categoría,
// agrupación y una serie por sucursal
export function getVentasTendencia(
  { dias, sucursalId, fechaInicio, fechaFin, categoria, agrupacion, porSucursal } = {}, op) {
  const qs = buildQS({
    dias, sucursal_id: sucursalId, fecha_inicio: fechaInicio, fecha_fin: fechaFin, categoria, agrupacion,
    por_sucursal: porSucursal,
  })
  return apiFetch(`/reportes/tendencias${qs}`, op)
}

export function getTopProductos(limite = 5, sucursalId = null, op) {
  return apiFetch(`/reportes/ventas/top-productos${buildQS({ limite, sucursal_id: sucursalId })}`, op)
}

// ── Reportes de ventas (vista Reportes, A9) ─────────
function filtrosReporte({ fechaInicio, fechaFin, sucursalId, categoria, agrupacion } = {}) {
  return buildQS({ fecha_inicio: fechaInicio, fecha_fin: fechaFin, sucursal_id: sucursalId, categoria, agrupacion })
}

export function getVentas(filtros, op) {
  return apiFetch(`/reportes/ventas${filtrosReporte(filtros)}`, op)
}

export function getComparativa(filtros, op) {
  return apiFetch(`/reportes/ventas/comparativa${filtrosReporte(filtros)}`, op)
}

export function getDistribucionCategorias({ fechaInicio, fechaFin, sucursalId } = {}, op) {
  return apiFetch(`/reportes/distribucion-categorias${filtrosReporte({ fechaInicio, fechaFin, sucursalId })}`, op)
}

export function getValorizado(sucursalId = null, op) {
  return apiFetch(`/consulta/inventario/valorizado${buildQS({ sucursal_id: sucursalId })}`, op)
}

// ── Inventario ─────────────────────────────────────
export function getInventarioResumen(sucursalId = null, op) {
  return apiFetch(`/consulta/inventario/resumen${buildQS({ sucursal_id: sucursalId })}`, op)
}

export function getInventario(params = {}, op) {
  return apiFetch(`/consulta/inventario${buildQS(params)}`, op)
}

export function getInventarioDetalle(idProducto, idSucursal, op) {
  return apiFetch(
    `/consulta/inventario/detalle${buildQS({ id_producto: idProducto, id_sucursal: idSucursal })}`, op)
}

// ── Alertas ────────────────────────────────────────
export function getAlertasResumen(sucursalId = null, op) {
  return apiFetch(`/alertas/resumen${buildQS({ sucursal_id: sucursalId })}`, op)
}

// Con page la API devuelve solo esa página (K2); sin ella, todas las alertas
export function getAlertas({ tipo, urgencia, sucursalId, page, pageSize } = {}, op) {
  const qs = buildQS({ tipo, urgencia, sucursal_id: sucursalId, page, page_size: pageSize })
  return apiFetch(`/alertas${qs}`, op)
}

// Alertas con IA (INV-28): salen del balance de INV-22, así que la primera
// consulta tras reiniciar el Core API espera al ML Service como Recomendaciones
export function getAlertasML({ tipo, urgencia, origen, categoria, sucursalId, page, pageSize } = {}, op) {
  const qs = buildQS({ tipo, urgencia, origen, categoria, sucursal_id: sucursalId, page, page_size: pageSize })
  return apiFetch(`/alertas/ml${qs}`, conTimeoutML(op))
}

// ── ML (INV-26 e INV-27) ───────────────────────────
// Pronóstico por ids, como Release 1 (G2). INV-79: fechaInicio y fechaFin (AAAA-MM-DD), opcionales
// ── Historial de conversaciones con Vera (INV-37) ──
// La decisión del usuario y el aviso de privacidad vigente (versión, plazo y responsable)
export function getConsentimientoHistorial(op) {
  return apiFetch('/chat/consentimiento', op)
}

// Guardar o no guardar; pasar a «No guardar» borra lo guardado
export function cambiarConsentimientoHistorial(aceptado, op) {
  return apiFetch('/chat/consentimiento', { ...op, method: 'PUT', body: { aceptado } })
}

export function getConversaciones(op) {
  return apiFetch('/chat/conversaciones', op)
}

export function getConversacion(id, op) {
  return apiFetch(`/chat/conversaciones/${id}`, op)
}

export function borrarConversacion(id, op) {
  return apiFetch(`/chat/conversaciones/${id}`, { ...op, method: 'DELETE' })
}

// INV-73: la calibración del pronóstico en el último mes con ventas (solo el gerente). La primera vez tras datos nuevos
// responde estado_calculo=calculando: la tarjeta vuelve a consultar
export function getCalibracion(op) {
  return apiFetch('/ml/calibracion', op)
}

// INV-80: horizonte de 7, 15 o 30 días hábiles; con fechaFin manda el largo del rango
export function predecir({ idProducto, idSucursal, fechaInicio, fechaFin, horizonte = 15 }, op) {
  return apiFetch('/ml/predict', {
    ...conTimeoutML(op),
    method: 'POST',
    body: {
      id_producto: idProducto, id_sucursal: idSucursal, horizonte,
      ...(fechaInicio ? { fecha_inicio: fechaInicio } : {}),
      ...(fechaFin ? { fecha_fin: fechaFin } : {}),
    },
  })
}

// Recomendaciones por nombre de sucursal (INV-23)
export function getRecomendacionesCompras({ sucursal, categoria, urgencia, incluirDetalle } = {}, op) {
  const qs = buildQS({ sucursal, categoria, urgencia, incluir_detalle: incluirDetalle })
  return apiFetch(`/ml/recomendaciones/compras${qs}`, conTimeoutML(op))
}

export function getRecomendacionesTransferencias({ sucursal, categoria, urgencia, incluirBalance } = {}, op) {
  const qs = buildQS({ sucursal, categoria, urgencia, incluir_balance: incluirBalance })
  return apiFetch(`/ml/recomendaciones/transferencias${qs}`, conTimeoutML(op))
}
