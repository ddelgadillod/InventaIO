import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MiCuenta from './MiCuenta'
import MenuUsuario from '../components/MenuUsuario'
import { iniciosPosibles, inicioDelRol } from '../rutas'
import { renderConUsuario, simularApi, simularConexion, USUARIOS } from '../test/utils'
import { guardarInicio, leerInicio } from '../utils/preferencias'

afterEach(() => window.localStorage.clear())

describe('Preferencias y página de inicio (INV-39, H2)', () => {
  it('guarda y lee la página de inicio por usuario; vacía, la borra', () => {
    expect(leerInicio(1)).toBeNull()
    expect(guardarInicio(1, '/alertas')).toBe(true)
    expect(leerInicio(1)).toBe('/alertas')
    expect(leerInicio(2)).toBeNull()
    guardarInicio(1, null)
    expect(leerInicio(1)).toBeNull()
    expect(leerInicio(null)).toBeNull()
    expect(guardarInicio(undefined, '/alertas')).toBe(false)
  })

  it('si el navegador no deja guardar, no falla', () => {
    const fallo = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('lleno') })
    expect(guardarInicio(1, '/alertas')).toBe(false)
    fallo.mockRestore()
    vi.spyOn(Storage.prototype, 'getItem').mockImplementationOnce(() => { throw new Error('privado') })
    expect(leerInicio(1)).toBeNull()
  })

  it('el inicio elegido manda si el rol lo ve; si no, el del rol', () => {
    expect(inicioDelRol('gerente', undefined, '/alertas')).toBe('/alertas')
    expect(inicioDelRol('gerente', undefined, '/no-existe')).toBe('/dashboard')
    expect(inicioDelRol('gerente', undefined, '/cuenta')).toBe('/dashboard')   // la cuenta no es un inicio
    expect(iniciosPosibles('admin_sucursal').map(r => r.label))
      .toEqual(['Dashboard', 'Inventario', 'Alertas', 'Reportes', 'Predicciones', 'Recomendaciones'])
  })
})

describe('MenuUsuario (INV-39, H2)', () => {
  it('muestra la cuenta y lleva a Mi cuenta o cierra la sesión', async () => {
    const onMiCuenta = vi.fn()
    const onSalir = vi.fn()
    render(<MenuUsuario user={USUARIOS.adminNorte} version="v4.1.0 · abc1234" onMiCuenta={onMiCuenta} onSalir={onSalir} />)
    const boton = screen.getByRole('button', { name: 'Cuenta de Andrés Rivera' })
    expect(boton).toHaveTextContent('AR')
    await userEvent.click(boton)
    expect(boton).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('admin.norte@inventaio.co')).toBeInTheDocument()
    expect(screen.getByText('Administrador de sucursal · LA 21')).toBeInTheDocument()
    expect(screen.getByText('v4.1.0 · abc1234')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Usuarios' })).not.toBeInTheDocument()   // el panel es del gerente
    await userEvent.click(screen.getByRole('button', { name: 'Mi cuenta' }))
    expect(onMiCuenta).toHaveBeenCalledOnce()
    expect(boton).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(boton)
    await userEvent.keyboard('{Escape}')
    expect(boton).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(boton)
    await userEvent.click(screen.getByRole('button', { name: 'Cerrar sesión' }))
    expect(onSalir).toHaveBeenCalledOnce()
  })
})

describe('Mi cuenta (INV-39, H2)', () => {
  it('muestra los datos; el correo, el rol y la ubicación no se editan', () => {
    simularApi()
    renderConUsuario(<MiCuenta />, USUARIOS.bodega)
    expect(screen.getByRole('heading', { name: 'Mi cuenta' })).toBeInTheDocument()
    expect(screen.getByLabelText('Nombre')).toHaveValue('Diego Sánchez')
    expect(screen.getByText('bodega@inventaio.co')).toBeInTheDocument()
    expect(screen.getByText('Lo cambia el gerente')).toBeInTheDocument()
    expect(screen.getByText('Administrador de bodega')).toBeInTheDocument()
    expect(screen.getByText('Bodega Central')).toBeInTheDocument()
    expect(screen.getAllByRole('textbox')).toHaveLength(1)   // solo el nombre
    expect(screen.getByRole('button', { name: 'Guardar' })).toBeDisabled()   // sin cambios
  })

  it('guarda el nombre sin espacios de sobra y actualiza la sesión', async () => {
    const api = simularApi({ 'PATCH /api/auth/me': ({ body }) => ({ body: { ...USUARIOS.gerente, nombre: body.nombre } }) })
    const { container } = renderConUsuario(<MiCuenta />, USUARIOS.gerente)
    expect(container).toBeTruthy()
    const campo = screen.getByLabelText('Nombre')
    await userEvent.clear(campo)
    await userEvent.type(campo, '  Carlos   Martínez Ruiz ')
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Nombre guardado.')
    const llamada = api.llamadas.find(l => l.metodo === 'PATCH')
    expect(llamada.body).toEqual({ nombre: 'Carlos Martínez Ruiz' })
    expect(llamada.headers['Content-Type']).toBe('application/json')   // como JSON, no como texto
    expect(campo).toHaveValue('Carlos Martínez Ruiz')
    expect(screen.getByText('Todas las ubicaciones')).toBeInTheDocument()
  })

  it('un error del servidor se muestra y el nombre no se pierde', async () => {
    simularApi({ 'PATCH /api/auth/me': { status: 422, body: { detail: 'El nombre no puede quedar vacío' } } })
    renderConUsuario(<MiCuenta />, USUARIOS.gerente)
    const campo = screen.getByLabelText('Nombre')
    await userEvent.type(campo, ' Jr')
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await waitFor(() => expect(screen.queryByText('Guardando…')).not.toBeInTheDocument())
    expect(screen.queryByText('Nombre guardado.')).not.toBeInTheDocument()
    expect(campo).toHaveValue('Carlos Martínez Jr')
  })

  it('sin conexión no deja guardar el nombre ni cambiar la contraseña', () => {
    simularApi()
    act(() => simularConexion(false))
    renderConUsuario(<MiCuenta />, USUARIOS.gerente)
    expect(screen.getByText('Para guardar el nombre se necesita conexión.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cambiar contraseña' })).toBeDisabled()
    act(() => simularConexion(true))
  })

  it('abre el cambio de contraseña y elige la página de inicio', async () => {
    simularApi()
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    await userEvent.click(screen.getByRole('button', { name: 'Cambiar contraseña' }))
    expect(screen.getByRole('dialog', { name: 'Cambiar contraseña' })).toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Cerrar'))
    const inicio = screen.getByLabelText('Página de inicio')
    expect(inicio).toHaveValue('/dashboard')
    await userEvent.selectOptions(inicio, '/alertas')
    expect(leerInicio(USUARIOS.adminNorte.id)).toBe('/alertas')
    expect(screen.getByRole('status')).toHaveTextContent('Al entrar en este navegador se abrirá esta página.')
  })
})

describe('MenuUsuario del gerente (INV-39, H4a)', () => {
  it('el gerente ve la entrada al panel de usuarios', async () => {
    const onUsuarios = vi.fn()
    render(<MenuUsuario user={USUARIOS.gerente} onMiCuenta={() => {}} onUsuarios={onUsuarios} onSalir={() => {}} />)
    await userEvent.click(screen.getByRole('button', { name: 'Cuenta de Carlos Martínez' }))
    await userEvent.click(screen.getByRole('button', { name: 'Usuarios' }))
    expect(onUsuarios).toHaveBeenCalledOnce()
  })
})

describe('Mi cuenta: historial de Vera (INV-37)', () => {
  const AVISO = { version: '2026-12-12', retencion_dias: 90, responsable: { nombre: null, correo: null } }
  const conDecision = aceptado => ({
    decision: aceptado === null ? null : { aceptado, version_aviso: '2026-12-12', registrado_en: '2026-12-12T20:00:00Z' },
    aviso: AVISO,
  })

  it('sin decisión, muestra el aviso y «Guardar» la registra', async () => {
    let actual = conDecision(null)
    const api = simularApi({
      'GET /api/chat/consentimiento': () => ({ body: actual }),
      'PUT /api/chat/consentimiento': ({ body }) => {
        actual = conDecision(body.aceptado)
        return { body: { ...actual, conversaciones_borradas: 0 } }
      },
    })
    renderConUsuario(<MiCuenta />, USUARIOS.adminNorte)
    const seccion = await screen.findByRole('region', { name: 'Historial de Vera' })
    expect(await within(seccion).findByText('Todavía no decidiste si guardar tus conversaciones con Vera.')).toBeInTheDocument()
    expect(seccion).toHaveTextContent('Responsable del tratamiento: pendiente.')
    await userEvent.click(within(seccion).getByRole('button', { name: 'Guardar mis conversaciones' }))
    expect(await within(seccion).findByRole('status')).toHaveTextContent('Tus conversaciones con Vera se guardarán desde ahora.')
    expect(await within(seccion).findByText('Tus conversaciones con Vera se guardan.')).toBeInTheDocument()
    expect(api.llamadas.find(l => l.metodo === 'PUT').body).toEqual({ aceptado: true })
  })

  it('dejar de guardar pide confirmación y dice cuántas se borraron', async () => {
    let actual = conDecision(true)
    const api = simularApi({
      'GET /api/chat/consentimiento': () => ({ body: actual }),
      'PUT /api/chat/consentimiento': () => {
        actual = conDecision(false)
        return { body: { ...actual, conversaciones_borradas: 3 } }
      },
    })
    renderConUsuario(<MiCuenta />, USUARIOS.gerente)
    const seccion = await screen.findByRole('region', { name: 'Historial de Vera' })
    await userEvent.click(await within(seccion).findByRole('button', { name: 'Dejar de guardar' }))
    const confirmar = within(seccion).getByRole('group', { name: 'Confirmar' })
    expect(confirmar).toHaveTextContent('Se borrarán todas tus conversaciones guardadas.')
    await userEvent.click(within(confirmar).getByRole('button', { name: 'Cancelar' }))
    expect(api.llamadas.some(l => l.metodo === 'PUT')).toBe(false)
    await userEvent.click(within(seccion).getByRole('button', { name: 'Dejar de guardar' }))
    await userEvent.click(within(seccion).getByRole('button', { name: 'Sí, dejar de guardar' }))
    expect(await within(seccion).findByRole('status'))
      .toHaveTextContent('Dejaste de guardar tus conversaciones: se borraron 3 conversaciones.')
    expect(await within(seccion).findByText('Tus conversaciones con Vera no se guardan.')).toBeInTheDocument()
    expect(api.llamadas.find(l => l.metodo === 'PUT').body).toEqual({ aceptado: false })
  })

  it('un error al cambiar la decisión se muestra', async () => {
    simularApi({
      'GET /api/chat/consentimiento': { body: conDecision(false) },
      'PUT /api/chat/consentimiento': { status: 503, body: { detail: 'Base no disponible' } },
    })
    renderConUsuario(<MiCuenta />, USUARIOS.gerente)
    const seccion = await screen.findByRole('region', { name: 'Historial de Vera' })
    await userEvent.click(await within(seccion).findByRole('button', { name: 'Guardar mis conversaciones' }))
    expect(await within(seccion).findByRole('alert')).toHaveTextContent('El servicio no está disponible en este momento.')
  })
})
