import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Usuarios from './Usuarios'
import { reiniciarSucursales } from '../hooks/useSucursales'
import { renderConUsuario, simularApi, USUARIOS } from '../test/utils'

const FECHA = '2026-12-11T15:00:00'
const LISTA = { items: [
  { id: 1, email: 'gerente@inventaio.co', nombre: 'Carlos Martínez', rol: 'gerente', id_sucursal: null, sucursal_nombre: null, activo: true, created_at: FECHA, updated_at: FECHA },
  { id: 3, email: 'admin.norte@inventaio.co', nombre: 'Andrés Rivera', rol: 'admin_sucursal', id_sucursal: 2, sucursal_nombre: 'LA 21', activo: true, created_at: FECHA, updated_at: FECHA },
  { id: 6, email: 'ex@inventaio.co', nombre: 'Eva Salida', rol: 'admin_bodega', id_sucursal: 5, sucursal_nombre: 'BODEGA_CENTRAL', activo: false, created_at: FECHA, updated_at: FECHA },
] }
const AUDITORIA = { items: [{ id: 1, ocurrido_en: FECHA, actor: 'Carlos Martínez', usuario: 'Eva Salida', accion: 'desactivar', detalle: {} }] }
const CLAVE = 'Ab3dEfGh1jKlMn0pQrStUvWx'

function abrir(rutas = {}) {
  const api = simularApi({ 'GET /api/admin/usuarios': { body: LISTA }, 'GET /api/admin/auditoria': { body: AUDITORIA }, ...rutas })
  renderConUsuario(<Usuarios />, USUARIOS.gerente)
  return api
}

const fila = nombre => screen.getByRole('cell', { name: new RegExp(`^${nombre}`) }).closest('tr')

beforeEach(() => reiniciarSucursales())

describe('Panel de usuarios del gerente (INV-39, H4a)', () => {
  it('lista los usuarios con su rol, ubicación y estado, y la actividad reciente', async () => {
    abrir()
    expect(await screen.findByRole('cell', { name: 'Andrés Rivera' })).toBeInTheDocument()
    expect(within(fila('Andrés Rivera')).getByText('Administrador de sucursal')).toBeInTheDocument()
    expect(within(fila('Andrés Rivera')).getByText('LA 21')).toBeInTheDocument()
    expect(within(fila('Eva Salida')).getByText('Bodega Central')).toBeInTheDocument()
    expect(within(fila('Eva Salida')).getByText('Inactivo')).toBeInTheDocument()
    expect(within(fila('Carlos Martínez')).getByText('Todas')).toBeInTheDocument()
    // Su propia cuenta no se desactiva
    expect(screen.getByRole('button', { name: 'Desactivar a Carlos Martínez' })).toBeDisabled()
    expect(await screen.findByText(/Carlos Martínez desactivó a Eva Salida/)).toBeInTheDocument()
  })

  it('crea un usuario y muestra su clave una sola vez', async () => {
    const api = abrir({ 'POST /api/admin/usuarios': ({ body }) => ({ status: 201, body: {
      usuario: { ...LISTA.items[1], id: 9, nombre: body.nombre, email: body.email }, clave: CLAVE } }) })
    await screen.findByRole('cell', { name: 'Andrés Rivera' })
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo usuario' }))
    const form = screen.getByRole('dialog', { name: 'Nuevo usuario' })
    await userEvent.type(within(form).getByLabelText('Nombre'), 'Ana Pérez')
    await userEvent.type(within(form).getByLabelText('Correo'), 'ana.perez@inventaio.co')
    expect(within(form).getByRole('button', { name: 'Crear usuario' })).toBeDisabled()   // falta la sucursal
    await userEvent.selectOptions(await within(form).findByLabelText('Sucursal'), '3')
    expect(within(form).queryByRole('option', { name: 'BODEGA_CENTRAL' })).not.toBeInTheDocument()
    await userEvent.click(within(form).getByRole('button', { name: 'Crear usuario' }))

    const dialogo = await screen.findByRole('dialog', { name: 'Clave de acceso' })
    expect(within(dialogo).getByLabelText('Clave')).toHaveTextContent(CLAVE)
    expect(within(dialogo).getByText('No se vuelve a mostrar.')).toBeInTheDocument()
    const creada = api.llamadas.find(l => l.metodo === 'POST' && l.ruta === '/api/admin/usuarios')
    expect(creada.body).toEqual({ nombre: 'Ana Pérez', email: 'ana.perez@inventaio.co', rol: 'admin_sucursal', id_sucursal: 3 })
    await userEvent.click(within(dialogo).getByRole('button', { name: 'Ya la guardé' }))
    expect(screen.queryByText(CLAVE)).not.toBeInTheDocument()
  })

  it('al crear un gerente o un administrador de bodega no pide sucursal', async () => {
    const api = abrir({ 'POST /api/admin/usuarios': ({ body }) => ({ status: 201, body: { usuario: { ...LISTA.items[0], id: 9, ...body }, clave: CLAVE } }) })
    await screen.findByRole('cell', { name: 'Andrés Rivera' })
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo usuario' }))
    const form = screen.getByRole('dialog', { name: 'Nuevo usuario' })
    await userEvent.type(within(form).getByLabelText('Nombre'), 'Beto Bodega')
    await userEvent.type(within(form).getByLabelText('Correo'), 'beto@inventaio.co')
    await userEvent.selectOptions(within(form).getByLabelText('Rol'), 'admin_bodega')
    expect(within(form).queryByLabelText('Sucursal')).not.toBeInTheDocument()
    expect(within(form).getByText('El administrador de bodega va con la Bodega Central.')).toBeInTheDocument()
    await userEvent.click(within(form).getByRole('button', { name: 'Crear usuario' }))
    await screen.findByRole('dialog', { name: 'Clave de acceso' })
    expect(api.llamadas.find(l => l.metodo === 'POST').body).toMatchObject({ rol: 'admin_bodega', id_sucursal: null })
  })

  it('edita solo lo que cambió; en su propia cuenta no puede cambiar el rol', async () => {
    const api = abrir({ 'PATCH /api/admin/usuarios/3': ({ body }) => ({ body: { ...LISTA.items[1], ...body } }) })
    await screen.findByRole('cell', { name: 'Andrés Rivera' })
    await userEvent.click(screen.getByRole('button', { name: 'Editar a Carlos Martínez' }))
    expect(screen.getByLabelText('Rol')).toBeDisabled()
    expect(screen.getByText('No puedes cambiar tu propio rol.')).toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Cerrar'))

    await userEvent.click(screen.getByRole('button', { name: 'Editar a Andrés Rivera' }))
    const form = screen.getByRole('dialog', { name: 'Editar a Andrés Rivera' })
    await userEvent.selectOptions(await within(form).findByLabelText('Sucursal'), '1')
    await userEvent.click(within(form).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(api.llamadas.find(l => l.metodo === 'PATCH').body).toEqual({ id_sucursal: 1 })
  })

  it('un error del API se muestra en el formulario y no se cierra', async () => {
    abrir({ 'POST /api/admin/usuarios': { status: 409, body: { detail: 'Ya existe un usuario con ese correo' } } })
    await screen.findByRole('cell', { name: 'Andrés Rivera' })
    await userEvent.click(screen.getByRole('button', { name: 'Nuevo usuario' }))
    const form = screen.getByRole('dialog', { name: 'Nuevo usuario' })
    await userEvent.type(within(form).getByLabelText('Nombre'), 'Ana')
    await userEvent.type(within(form).getByLabelText('Correo'), 'gerente@inventaio.co')
    await userEvent.selectOptions(within(form).getByLabelText('Rol'), 'gerente')
    await userEvent.click(within(form).getByRole('button', { name: 'Crear usuario' }))
    expect(await within(form).findByText(/Ya existe un usuario con ese correo/)).toBeInTheDocument()
  })

  it('desactiva y activa con confirmación, y restablece la clave mostrándola una vez', async () => {
    const api = abrir({
      'POST /api/admin/usuarios/3/desactivar': { body: { ...LISTA.items[1], activo: false } },
      'POST /api/admin/usuarios/6/activar': { body: { ...LISTA.items[2], activo: true } },
      'POST /api/admin/usuarios/3/restablecer-clave': { body: { usuario: LISTA.items[1], clave: CLAVE } },
    })
    await screen.findByRole('cell', { name: 'Andrés Rivera' })
    await userEvent.click(screen.getByRole('button', { name: 'Desactivar a Andrés Rivera' }))
    const confirmar = screen.getByRole('dialog', { name: 'Desactivar a Andrés Rivera' })
    expect(confirmar).toHaveTextContent('su sesión abierta se cierra')
    await userEvent.click(within(confirmar).getByRole('button', { name: 'Desactivar' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: 'Activar a Eva Salida' }))
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Activar' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    await userEvent.click(screen.getByRole('button', { name: 'Restablecer la clave de Andrés Rivera' }))
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Restablecer' }))
    expect(within(await screen.findByRole('dialog', { name: 'Clave de acceso' })).getByLabelText('Clave')).toHaveTextContent(CLAVE)
    const posts = api.llamadas.filter(l => l.metodo === 'POST').map(l => l.ruta)
    expect(posts).toEqual(['/api/admin/usuarios/3/desactivar', '/api/admin/usuarios/6/activar', '/api/admin/usuarios/3/restablecer-clave'])
  })

  it('copia la clave al portapapeles', async () => {
    const escribir = vi.fn().mockResolvedValue()
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: escribir }, configurable: true })
    abrir({ 'POST /api/admin/usuarios/3/restablecer-clave': { body: { usuario: LISTA.items[1], clave: CLAVE } } })
    await screen.findByRole('cell', { name: 'Andrés Rivera' })
    await userEvent.click(screen.getByRole('button', { name: 'Restablecer la clave de Andrés Rivera' }))
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Restablecer' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Copiar la clave' }))
    expect(escribir).toHaveBeenCalledWith(CLAVE)
    expect(await screen.findByText('Copiada.')).toBeInTheDocument()
  })

  it('envía recordatorios a todos o a una persona desde el panel, no a sí mismo ni a una inactiva', async () => {
    abrir()
    await screen.findByRole('cell', { name: 'Andrés Rivera' })
    expect(screen.queryByRole('button', { name: 'Enviar un recordatorio a Carlos Martínez' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Enviar un recordatorio a Eva Salida' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Enviar un recordatorio a Andrés Rivera' }))
    const form = screen.getByRole('dialog', { name: 'Enviar recordatorio' })
    expect(within(form).getByLabelText('Para')).toHaveValue('usuario')
    await waitFor(() => expect(within(form).getByLabelText('Persona')).toHaveValue('3'))
    await userEvent.click(within(form).getByLabelText('Cerrar'))
    await userEvent.click(screen.getByRole('button', { name: 'Enviar recordatorio' }))
    expect(within(screen.getByRole('dialog', { name: 'Enviar recordatorio' })).getByLabelText('Para')).toHaveValue('todos')
  })
})
