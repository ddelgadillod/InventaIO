import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MiCuenta from '../pages/MiCuenta'
import * as client from '../api/client'
import { renderConUsuario, simularApi, simularConexion, USUARIOS } from '../test/utils'
import { CLAVE, quitarPush, simularPush, suscripcionFalsa } from '../test/push'

const OTRA_CLAVE = 'BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM'
const ENDPOINT = 'https://fcm.googleapis.com/fcm/send/celular'

afterEach(() => {
  quitarPush()
  simularConexion(true)
})

function rutas({ clave = { body: { clave_publica: CLAVE } }, dispositivos = 0, ...otras } = {}) {
  let cuenta = dispositivos
  return simularApi({
    'GET /api/chat/consentimiento': { body: { decision: null, aviso: { texto: 'Aviso', version: '1' } } },
    'GET /api/push/clave': clave,
    'GET /api/push/suscripciones': () => ({ body: { dispositivos: cuenta } }),
    'POST /api/push/suscripciones': () => ({ status: 201, body: { dispositivos: (cuenta = Math.max(cuenta, 0) + 1) } }),
    'DELETE /api/push/suscripciones': () => { cuenta -= 1; return { status: 204 } },
    ...otras,
  })
}

const seccion = () => screen.findByRole('region', { name: 'Notificaciones en este dispositivo' })

describe('Notificaciones en este dispositivo (INV-71)', () => {
  it('activa: pide el permiso, suscribe con la clave del servidor y guarda la suscripción', async () => {
    const { pushManager, notificacion } = simularPush()
    const api = rutas({ dispositivos: 1 })
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    expect(await screen.findByText('Este dispositivo no recibe notificaciones.')).toBeInTheDocument()
    expect(screen.getByText(/Los recordatorios del gerente, al momento/)).toBeInTheDocument()
    expect(screen.getByText('Tienes las notificaciones activas en 1 dispositivo.')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Activar en este dispositivo' }))
    expect(await screen.findByText('Listo: este dispositivo recibirá las notificaciones.')).toBeInTheDocument()
    expect(notificacion.requestPermission).toHaveBeenCalledOnce()
    const { userVisibleOnly, applicationServerKey } = pushManager.subscribe.mock.calls[0][0]
    expect(userVisibleOnly).toBe(true)
    expect(applicationServerKey).toHaveLength(65)
    const guardada = api.llamadas.find(l => l.metodo === 'POST' && l.ruta === '/api/push/suscripciones')
    expect(guardada.body).toEqual({ endpoint: ENDPOINT, expirationTime: null, keys: { p256dh: 'BPclave', auth: 'secreto' } })
    expect(screen.getByText('Este dispositivo recibe notificaciones.')).toBeInTheDocument()
    expect(screen.getByText('Tienes las notificaciones activas en 2 dispositivos.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Desactivar en este dispositivo' })).toBeInTheDocument()
  })

  it('el gerente lee que recibe el resumen de todas las ubicaciones', async () => {
    simularPush()
    rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.gerente)
    expect(await screen.findByText(/el resumen de las alertas críticas de todas las ubicaciones/)).toBeInTheDocument()
    expect(screen.queryByText(/Tienes las notificaciones activas/)).not.toBeInTheDocument()   // 0 dispositivos
  })

  it('ya activa: la vuelve a guardar al abrir y desactiva borrándola del servidor y del navegador', async () => {
    const s = suscripcionFalsa()
    simularPush({ permiso: 'granted', suscripcion: s })
    const api = rutas({ dispositivos: 0 })
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    expect(await screen.findByText('Este dispositivo recibe notificaciones.')).toBeInTheDocument()
    expect(api.llamadas.filter(l => l.metodo === 'POST' && l.ruta === '/api/push/suscripciones')).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: 'Desactivar en este dispositivo' }))
    expect(await screen.findByText('Este dispositivo ya no recibirá notificaciones.')).toBeInTheDocument()
    expect(api.llamadas.find(l => l.metodo === 'DELETE').body).toEqual({ endpoint: ENDPOINT })
    expect(s.unsubscribe).toHaveBeenCalledOnce()
    expect(screen.getByText('Este dispositivo no recibe notificaciones.')).toBeInTheDocument()
  })

  it('una suscripción con otra clave (la clave cambió) se descarta y queda sin activar', async () => {
    const vieja = suscripcionFalsa(ENDPOINT, OTRA_CLAVE)
    simularPush({ permiso: 'granted', suscripcion: vieja })
    const api = rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    expect(await screen.findByText('Este dispositivo no recibe notificaciones.')).toBeInTheDocument()
    expect(vieja.unsubscribe).toHaveBeenCalledOnce()
    expect(api.llamadas.some(l => l.metodo === 'POST')).toBe(false)
  })

  it.each([
    ['bloqueadas por el navegador', { permiso: 'denied' }, /están bloqueadas para InventAI\/o/],
  ])('%s: lo explica y no ofrece el botón', async (_, opciones, texto) => {
    simularPush(opciones)
    rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    expect(await screen.findByText(texto)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Activar en este dispositivo' })).not.toBeInTheDocument()
  })

  it('si al pedir el permiso lo bloquean, lo explica', async () => {
    simularPush({ respuestaPermiso: 'denied' })
    const api = rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    await userEvent.click(await screen.findByRole('button', { name: 'Activar en este dispositivo' }))
    expect(await screen.findByText(/están bloqueadas para InventAI\/o/)).toBeInTheDocument()
    expect(api.llamadas.some(l => l.metodo === 'POST')).toBe(false)
  })

  it('si cierran la pregunta del permiso sin decidir, avisa y sigue sin activar', async () => {
    const { pushManager } = simularPush({ respuestaPermiso: 'default' })
    rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    await userEvent.click(await screen.findByRole('button', { name: 'Activar en este dispositivo' }))
    expect(await screen.findByText('No se activaron: el navegador no dio el permiso.')).toBeInTheDocument()
    expect(pushManager.subscribe).not.toHaveBeenCalled()
  })

  it('sin push en el servidor (503): no disponible, sin botón', async () => {
    simularPush()
    rutas({ clave: { status: 503, body: { detail: 'Las notificaciones push no están configuradas en este ambiente' } } })
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    expect(await screen.findByText('Las notificaciones no están disponibles en este momento.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Activar/ })).not.toBeInTheDocument()
  })

  it('navegador sin push: lo dice, sin consultar al servidor', async () => {
    const api = rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    expect(await screen.findByText('Este navegador no puede recibir notificaciones.')).toBeInTheDocument()
    expect(api.llamadas.some(l => l.ruta.startsWith('/api/push'))).toBe(false)
  })

  it('iPhone sin la aplicación instalada: explica cómo instalarla', async () => {
    vi.spyOn(window.navigator, 'userAgent', 'get').mockReturnValue('Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X)')
    rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    expect(await screen.findByText(/toca Compartir y «Agregar a inicio»/)).toBeInTheDocument()
  })

  it('si el navegador no logra suscribirse, avisa y no guarda nada', async () => {
    simularPush({ fallaSuscribir: true })
    const api = rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    await userEvent.click(await screen.findByRole('button', { name: 'Activar en este dispositivo' }))
    expect(await screen.findByText('El navegador no pudo activar las notificaciones. Intenta de nuevo.')).toBeInTheDocument()
    expect(api.llamadas.some(l => l.metodo === 'POST')).toBe(false)
  })

  it('si el servidor no la guarda, la borra del navegador para no mostrarla activa', async () => {
    const { navegador } = simularPush()
    rutas({ 'POST /api/push/suscripciones': { status: 503, body: { detail: 'Base no disponible' } } })
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    await userEvent.click(await screen.findByRole('button', { name: 'Activar en este dispositivo' }))
    expect(await screen.findByText('El servicio no está disponible en este momento.')).toBeInTheDocument()
    expect(navegador.suscripcion).toBeNull()
    expect(screen.getByText('Este dispositivo no recibe notificaciones.')).toBeInTheDocument()
  })

  it('si falla la consulta inicial, ofrece reintentar', async () => {
    simularPush()
    let primera = true
    rutas({ clave: () => (primera ? ((primera = false), { status: 500, body: {} }) : { body: { clave_publica: CLAVE } }) })
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    await userEvent.click(await screen.findByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByText('Este dispositivo no recibe notificaciones.')).toBeInTheDocument()
  })

  it('sin conexión, el botón se desactiva', async () => {
    simularPush()
    rutas()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    const boton = await screen.findByRole('button', { name: 'Activar en este dispositivo' })
    simularConexion(false)
    await waitFor(() => expect(boton).toBeDisabled())
    expect(await seccion()).toHaveTextContent('Para cambiarlo se necesita conexión.')
  })
})

describe('Cerrar sesión deja de enviar a este dispositivo (INV-71)', () => {
  it('borra la suscripción en el servidor y en el navegador antes de cerrar', async () => {
    const s = suscripcionFalsa()
    simularPush({ permiso: 'granted', suscripcion: s })
    client.setTokens('a', 'r')
    const api = simularApi({ 'DELETE /api/push/suscripciones': { status: 204 }, 'POST /api/auth/logout': { body: {} } })
    await client.logout()
    expect(api.llamadas.map(l => `${l.metodo} ${l.ruta}`)).toEqual(['DELETE /api/push/suscripciones',
      'POST /api/auth/logout'])
    expect(api.llamadas[0].headers.Authorization).toBe('Bearer a')
    expect(s.unsubscribe).toHaveBeenCalledOnce()
  })

  it('si el servidor no responde, la borra del navegador igual y cierra la sesión', async () => {
    const s = suscripcionFalsa()
    simularPush({ permiso: 'granted', suscripcion: s })
    client.setTokens('a', 'r')
    simularApi({ 'DELETE /api/push/suscripciones': { status: 500 }, 'POST /api/auth/logout': { body: {} } })
    await client.logout()
    expect(s.unsubscribe).toHaveBeenCalledOnce()
    expect(client.getTokens().access).toBeNull()
  })

  it('sin suscripción ni soporte, cierra como siempre', async () => {
    client.setTokens('a', 'r')
    const api = simularApi({ 'POST /api/auth/logout': { body: {} } })
    await client.logout()
    expect(api.llamadas.map(l => l.ruta)).toEqual(['/api/auth/logout'])
  })
})
