import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import BotonRecordatorio from './BotonRecordatorio'
import CampanaNotificaciones from './CampanaNotificaciones'
import FormRecordatorio from './FormRecordatorio'
import { reiniciarSucursales } from '../hooks/useSucursales'
import { renderConUsuario, simularApi, USUARIOS } from '../test/utils'

const FECHA = '2026-12-11T20:00:00Z'
const NOTAS = { no_leidas: 2, items: [
  { id: 7, titulo: 'Revisar stock crítico', mensaje: 'Antes del cierre.', enlace: '/alertas', remitente: 'Carlos Martínez', creada_en: FECHA, leida: false },
  { id: 6, titulo: 'Inventario del mes', mensaje: 'Gracias.', enlace: null, remitente: 'Carlos Martínez', creada_en: FECHA, leida: false },
  { id: 5, titulo: 'Bienvenida', mensaje: 'Hola.', enlace: null, remitente: 'Carlos Martínez', creada_en: FECHA, leida: true },
] }
const USUARIOS_API = { items: [
  { id: 1, email: 'gerente@inventaio.co', nombre: 'Carlos Martínez', rol: 'gerente', activo: true },
  { id: 3, email: 'admin.norte@inventaio.co', nombre: 'Andrés Rivera', rol: 'admin_sucursal', activo: true },
  { id: 6, email: 'ex@inventaio.co', nombre: 'Eva Salida', rol: 'admin_bodega', activo: false },
] }

beforeEach(() => reiniciarSucursales())
afterEach(() => vi.useRealTimers())

describe('CampanaNotificaciones (INV-39, H4b)', () => {
  it('muestra las no leídas; al elegir una la marca y lleva a su página', async () => {
    const api = simularApi({ 'GET /api/notificaciones': { body: NOTAS }, 'POST /api/notificaciones/7/leida': { body: { marcadas: 1 } } })
    const onIr = vi.fn()
    render(<CampanaNotificaciones onIr={onIr} />)
    const campana = await screen.findByRole('button', { name: 'Notificaciones: 2 sin leer' })
    expect(campana).toHaveTextContent('2')
    await userEvent.click(campana)
    expect(screen.getAllByText(/De Carlos Martínez/)).toHaveLength(3)
    await userEvent.click(screen.getByRole('button', { name: /Revisar stock crítico/ }))
    expect(onIr).toHaveBeenCalledWith('/alertas')
    expect(screen.getByRole('button', { name: 'Notificaciones: 1 sin leer' })).toBeInTheDocument()
    await waitFor(() => expect(api.llamadas.some(l => l.metodo === 'POST' && l.ruta === '/api/notificaciones/7/leida')).toBe(true))
  })

  it('marca todas como leídas y, sin notificaciones, lo dice', async () => {
    const api = simularApi({ 'GET /api/notificaciones': { body: NOTAS }, 'POST /api/notificaciones/leidas': { body: { marcadas: 2 } } })
    render(<CampanaNotificaciones onIr={() => {}} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Notificaciones: 2 sin leer' }))
    await userEvent.click(screen.getByRole('button', { name: 'Marcar todas como leídas' }))
    expect(screen.getByRole('button', { name: 'Notificaciones' })).toBeInTheDocument()
    expect(api.llamadas.some(l => l.ruta === '/api/notificaciones/leidas')).toBe(true)

    simularApi({ 'GET /api/notificaciones': { body: { no_leidas: 0, items: [] } } })
    await userEvent.keyboard('{Escape}')
    await userEvent.click(screen.getByRole('button', { name: 'Notificaciones' }))
    expect(await screen.findByText('No tienes notificaciones.')).toBeInTheDocument()
  })

  it('vuelve a consultar cada minuto con la pestaña a la vista', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const api = simularApi({ 'GET /api/notificaciones': { body: { no_leidas: 0, items: [] } } })
    render(<CampanaNotificaciones onIr={() => {}} />)
    const consultas = () => api.llamadas.filter(l => l.ruta === '/api/notificaciones').length
    await waitFor(() => expect(consultas()).toBe(1))
    await act(async () => { vi.advanceTimersByTime(60_000) })
    await waitFor(() => expect(consultas()).toBe(2))
  })

  it('si la consulta falla, la campana sigue sin número', async () => {
    simularApi({ 'GET /api/notificaciones': { status: 500, body: {} } })
    render(<CampanaNotificaciones onIr={() => {}} />)
    expect(await screen.findByRole('button', { name: 'Notificaciones' })).toBeInTheDocument()
  })
})

describe('FormRecordatorio (INV-39, H4b)', () => {
  it('envía a una persona activa (no a sí mismo ni a una desactivada) y dice a cuántas llegó', async () => {
    const api = simularApi({ 'GET /api/admin/usuarios': { body: USUARIOS_API }, 'POST /api/admin/recordatorios': { status: 201, body: { enviados: 1 } } })
    const onEnviado = vi.fn()
    renderConUsuario(<FormRecordatorio onEnviado={onEnviado} onCerrar={() => {}} />, USUARIOS.gerente)
    const persona = await screen.findByLabelText('Persona')
    await waitFor(() => expect(within(persona).getAllByRole('option')).toHaveLength(2))   // «Elegir» y Andrés
    expect(within(persona).queryByRole('option', { name: /Eva Salida/ })).not.toBeInTheDocument()
    await userEvent.selectOptions(persona, '3')
    await userEvent.type(screen.getByLabelText('Título'), 'Revisar stock')
    await userEvent.type(screen.getByLabelText('Mensaje'), 'Antes del cierre.')
    await userEvent.selectOptions(screen.getByLabelText('Lleva a la página'), '/alertas')
    await userEvent.click(screen.getByRole('button', { name: 'Enviar' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Enviado a 1 persona.')
    expect(onEnviado).toHaveBeenCalledWith(1)
    expect(api.llamadas.find(l => l.metodo === 'POST').body)
      .toEqual({ para: 'usuario', id_usuario: 3, titulo: 'Revisar stock', mensaje: 'Antes del cierre.', enlace: '/alertas' })
  })

  it('a una ubicación o a todos, sin página; un error del API se muestra', async () => {
    const api = simularApi({ 'POST /api/admin/recordatorios': { status: 409, body: { detail: 'La ubicación no tiene usuarios activos' } } })
    renderConUsuario(<FormRecordatorio onCerrar={() => {}} />, USUARIOS.gerente)
    await userEvent.selectOptions(screen.getByLabelText('Para'), 'sucursal')
    const ubicacion = screen.getByLabelText('Ubicación')
    await waitFor(() => expect(within(ubicacion).getByRole('option', { name: 'Bodega Central' })).toBeInTheDocument())
    await userEvent.selectOptions(ubicacion, '2')
    await userEvent.type(screen.getByLabelText('Título'), 'T')
    await userEvent.type(screen.getByLabelText('Mensaje'), 'M')
    await userEvent.click(screen.getByRole('button', { name: 'Enviar' }))
    expect(await screen.findByText(/no tiene usuarios activos/)).toBeInTheDocument()
    expect(api.llamadas.find(l => l.metodo === 'POST').body).toMatchObject({ para: 'sucursal', id_sucursal: 2, enlace: null })
  })

  it('con la persona puesta desde una fila, espera a que cargue la lista para dejar enviar', async () => {
    let soltar
    const lista = new Promise(resolve => { soltar = resolve })
    simularApi({ 'GET /api/admin/usuarios': () => lista.then(() => ({ body: USUARIOS_API })) })
    renderConUsuario(<FormRecordatorio inicial={{ para: 'usuario', id_usuario: '3', titulo: 'T', mensaje: 'M' }} onCerrar={() => {}} />,
      USUARIOS.gerente)
    expect(screen.getByRole('option', { name: 'Cargando personas…' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Enviar' })).toBeDisabled()
    await act(async () => { soltar() })
    await waitFor(() => expect(screen.getByLabelText('Persona')).toHaveValue('3'))
    expect(screen.getByRole('button', { name: 'Enviar' })).toBeEnabled()
  })

  it('si la lista de personas no carga, lo dice y deja reintentar, sin dejar enviar', async () => {
    simularApi({ 'GET /api/admin/usuarios': { status: 500, body: {} } })
    renderConUsuario(<FormRecordatorio inicial={{ para: 'usuario', id_usuario: '3', titulo: 'T', mensaje: 'M' }} onCerrar={() => {}} />,
      USUARIOS.gerente)
    expect(await screen.findByRole('alert')).toHaveTextContent('Error del servidor')
    expect(screen.getByRole('button', { name: 'Enviar' })).toBeDisabled()
    simularApi({ 'GET /api/admin/usuarios': { body: USUARIOS_API } })
    await userEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Enviar' })).toBeEnabled())
  })

  it('no deja enviar sin destino, título o mensaje', async () => {
    simularApi()
    renderConUsuario(<FormRecordatorio inicial={{ para: 'todos' }} onCerrar={() => {}} />, USUARIOS.gerente)
    const enviar = screen.getByRole('button', { name: 'Enviar' })
    expect(enviar).toBeDisabled()
    await userEvent.type(screen.getByLabelText('Título'), 'T')
    await userEvent.type(screen.getByLabelText('Mensaje'), '   ')
    expect(enviar).toBeDisabled()
  })
})

describe('BotonRecordatorio desde una alerta (INV-39, H4b)', () => {
  const ALERTA = { tipo: 'stock_critico', urgencia: 'critica', nombre_producto: 'ARROZ X 500', sucursal: 'LA 21', id_sucursal: 2,
    detalle: 'Quedan 2 días de cobertura' }

  it('el gerente lo abre con la ubicación, el producto y el detalle ya puestos', async () => {
    simularApi()
    renderConUsuario(<BotonRecordatorio alerta={ALERTA} />, USUARIOS.gerente)
    await userEvent.click(screen.getByRole('button', { name: 'Enviar un recordatorio sobre ARROZ X 500' }))
    expect(screen.getByLabelText('Para')).toHaveValue('sucursal')
    expect(screen.getByLabelText('Título')).toHaveValue('Alerta crítica: ARROZ X 500')
    expect(screen.getByLabelText('Mensaje')).toHaveValue('LA 21 · Stock crítico: Quedan 2 días de cobertura')
    expect(screen.getByLabelText('Lleva a la página')).toHaveValue('/alertas')
    await waitFor(() => expect(screen.getByLabelText('Ubicación')).toHaveValue('2'))
  })

  it('los administradores no lo ven', () => {
    renderConUsuario(<BotonRecordatorio alerta={ALERTA} />, USUARIOS.adminNorte)
    expect(screen.queryByRole('button', { name: /Enviar un recordatorio/ })).not.toBeInTheDocument()
  })
})
