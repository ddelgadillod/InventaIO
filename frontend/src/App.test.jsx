import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import App from './App'
import { setTokens } from './api/client'
import { simularApi, simularConexion, textoSSE, USUARIOS } from './test/utils'
import { FLUJO_ALERTAS } from './test/vera'
import { VERSION_TEXTO } from './version'
// Las vistas se cargan con lazy (A11); importarlas antes evita que la prueba
// dependa de lo que tarda la primera carga de recharts con la suite en paralelo
import './pages/Dashboard'
import './pages/Alertas'

function abrir(usuario, ruta) {
  setTokens('a', 'r')
  simularApi({ 'GET /api/auth/me': { body: usuario } })
  return render(<MemoryRouter initialEntries={[ruta]}><App /></MemoryRouter>)
}

const menu = () => within(screen.getByRole('navigation', { name: 'Menú principal' })).getAllByRole('button').map(b => b.textContent)
// INV-39 (H1, H3): Alertas, Reportes y Recomendaciones van arriba a la derecha
const accesos = () => within(screen.getByRole('navigation', { name: 'Accesos rápidos' })).getAllByRole('button')

describe('App con la sesión real', () => {
  it('la barra superior muestra la página y la versión; el admin de sucursal, además, su sucursal (INV-68, U2)', async () => {
    const { unmount } = abrir(USUARIOS.gerente, '/dashboard')
    await screen.findByRole('heading', { name: 'Dashboard' })
    const barra = screen.getByRole('banner')
    expect(within(barra).getByText('Dashboard')).toBeInTheDocument()
    expect(within(barra).getByText(VERSION_TEXTO)).toBeInTheDocument()
    unmount()
    abrir(USUARIOS.adminPrincipal, '/dashboard')
    await screen.findByRole('heading', { name: 'Dashboard' })
    expect(within(screen.getByRole('banner')).getByText('PRINCIPAL')).toBeInTheDocument()
  })

  it('el menú sale de RUTAS y el admin_bodega entra al Dashboard (A2.9, H2)', async () => {
    abrir(USUARIOS.bodega, '/')
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument()
    expect(menu()).toEqual(['Dashboard', 'Inventario', 'Predicciones'])
    expect(accesos().map(b => b.getAttribute('aria-label'))).toEqual(['Reportes', 'Recomendaciones', 'Alertas'])
    // En pantallas angostas el menú se abre y se cierra con estos botones de solo ícono
    expect(screen.getByRole('button', { name: 'Abrir menú' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Cerrar menú' })).toBeInTheDocument()
  })

  it('en pantallas angostas el menú cerrado no recibe el foco y "Abrir menú" dice si está abierto', async () => {
    vi.stubGlobal('matchMedia', media => ({ matches: false, media, addEventListener() {}, removeEventListener() {} }))
    abrir(USUARIOS.gerente, '/dashboard')
    await screen.findByRole('heading', { name: 'Dashboard' })
    const menuLateral = document.getElementById('menu-lateral')
    const abrirMenu = screen.getByRole('button', { name: 'Abrir menú' })
    expect(menuLateral).toHaveAttribute('inert')
    expect(abrirMenu).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(abrirMenu)
    expect(menuLateral).not.toHaveAttribute('inert')
    expect(abrirMenu).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(within(menuLateral).getByRole('button', { name: 'Cerrar menú' }))
    expect(menuLateral).toHaveAttribute('inert')
  })

  it('una ruta desconocida vuelve al inicio del rol', async () => {
    abrir(USUARIOS.adminPrincipal, '/no-existe')
    expect(await screen.findByRole('heading', { name: 'Dashboard' })).toBeInTheDocument()
    expect(screen.getAllByText('PRINCIPAL').length).toBeGreaterThan(0)
  })

  it('el menú navega y abre el cambio de contraseña desde Mi cuenta (A3.7, INV-39 H2)', async () => {
    abrir(USUARIOS.gerente, '/dashboard')
    await userEvent.click(await screen.findByRole('button', { name: 'Alertas' }))
    expect(await screen.findByRole('heading', { name: 'Alertas' })).toBeInTheDocument()
    // La cuenta va en el menú de usuario del encabezado, no en el pie del menú lateral
    await userEvent.click(screen.getByRole('button', { name: 'Cuenta de Carlos Martínez' }))
    await userEvent.click(screen.getByRole('button', { name: 'Mi cuenta' }))
    expect(await screen.findByRole('heading', { name: 'Mi cuenta' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Cambiar contraseña' }))
    expect(screen.getByRole('dialog', { name: 'Cambiar contraseña' })).toBeInTheDocument()
    await userEvent.click(screen.getByLabelText('Cerrar'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('Vera está para los 3 roles y su conversación sigue al cambiar de ruta (INV-35, CA 1)', async () => {
    abrir(USUARIOS.adminPrincipal, '/dashboard')
    simularApi({
      'GET /api/auth/me': { body: USUARIOS.adminPrincipal },
      'POST /api/chat/message': { sse: textoSSE(FLUJO_ALERTAS) },
    })
    await screen.findByRole('heading', { name: 'Dashboard' })
    await userEvent.click(screen.getByRole('button', { name: 'Abrir el chat con Vera' }))
    const campo = await screen.findByRole('textbox', { name: 'Escribe tu pregunta a Vera' })
    await userEvent.type(campo, '¿Alertas?{Enter}')
    await screen.findByRole('button', { name: '¿Quieres ver las alertas críticas?' })
    await userEvent.click(screen.getByRole('button', { name: 'Alertas' }))
    expect(await screen.findByRole('heading', { name: 'Alertas' })).toBeInTheDocument()
    expect(screen.getByText('¿Alertas?')).toBeInTheDocument()
    // Cerrar y volver a abrir tampoco la pierde
    await userEvent.click(screen.getByRole('button', { name: 'Cerrar el chat' }))
    await userEvent.click(screen.getByRole('button', { name: 'Abrir el chat con Vera' }))
    expect(await screen.findByText('¿Alertas?')).toBeInTheDocument()
  })

  it('en móvil Vera ocupa la pantalla: lo de atrás no recibe el foco hasta cerrarla', async () => {
    vi.stubGlobal('matchMedia', media => ({ matches: false, media, addEventListener() {}, removeEventListener() {} }))
    abrir(USUARIOS.gerente, '/dashboard')
    await screen.findByRole('heading', { name: 'Dashboard' })
    const principal = screen.getByRole('main').parentElement
    expect(principal).not.toHaveAttribute('inert')
    await userEvent.click(screen.getByRole('button', { name: 'Abrir el chat con Vera' }))
    await screen.findByRole('textbox', { name: 'Escribe tu pregunta a Vera' })
    expect(principal).toHaveAttribute('inert')
    expect(document.getElementById('menu-lateral')).toHaveAttribute('inert')
    await userEvent.click(screen.getByRole('button', { name: 'Cerrar el chat' }))
    expect(principal).not.toHaveAttribute('inert')
  })

  it('en pantalla ancha Vera flota sin bloquear la página; maximizada, sí', async () => {
    abrir(USUARIOS.gerente, '/dashboard')
    await screen.findByRole('heading', { name: 'Dashboard' })
    const principal = screen.getByRole('main').parentElement
    await userEvent.click(screen.getByRole('button', { name: 'Abrir el chat con Vera' }))
    await screen.findByRole('textbox', { name: 'Escribe tu pregunta a Vera' })
    expect(principal).not.toHaveAttribute('inert')
    // La ventana es fija: no ocupa lugar entre las columnas ni angosta la página
    expect(screen.getByRole('dialog', { name: 'Chat con Vera' })).toHaveClass('fixed')
    await userEvent.click(screen.getByRole('button', { name: 'Maximizar' }))
    expect(principal).toHaveAttribute('inert')
    await userEvent.click(screen.getByRole('button', { name: 'Restaurar el tamaño' }))
    expect(principal).not.toHaveAttribute('inert')
  })

  it('el primer Tab ofrece «Saltar al contenido» y lleva el foco a la página (M13 de INV-35)', async () => {
    abrir(USUARIOS.gerente, '/dashboard')
    await screen.findByRole('heading', { name: 'Dashboard' })
    await userEvent.tab()
    const saltar = screen.getByRole('link', { name: 'Saltar al contenido' })
    expect(saltar).toHaveFocus()
    await userEvent.click(saltar)
    expect(screen.getByRole('main')).toHaveFocus()
  })

  it('el título de la pestaña sigue la página (M6 de INV-35)', async () => {
    abrir(USUARIOS.gerente, '/dashboard')
    await screen.findByRole('heading', { name: 'Dashboard' })
    expect(document.title).toBe('Dashboard · InventAI/o')
    await userEvent.click(screen.getByRole('button', { name: 'Alertas' }))
    await screen.findByRole('heading', { name: 'Alertas' })
    expect(document.title).toBe('Alertas · InventAI/o')
  })

  it('sin sesión manda al login', async () => {
    simularApi()
    render(<MemoryRouter initialEntries={['/inventario']}><App /></MemoryRouter>)
    expect(await screen.findByPlaceholderText('tucorreo@inventaio.co')).toBeInTheDocument()
    expect(document.title).toBe('Iniciar sesión · InventAI/o')
  })
})

describe('App sin conexión (INV-70)', () => {
  it('el Dashboard y las Alertas siguen; los demás módulos quedan desactivados y Vera lo dice', async () => {
    abrir(USUARIOS.gerente, '/dashboard')
    await screen.findByRole('heading', { name: 'Dashboard' })
    act(() => simularConexion(false))
    const botones = Object.fromEntries(within(screen.getByRole('navigation', { name: 'Menú principal' })).getAllByRole('button')
      .map(b => [b.textContent.replace('Requiere conexión', ''), b]))
    expect(botones.Dashboard).toBeEnabled()
    for (const modulo of ['Inventario', 'Predicciones']) {
      expect(botones[modulo]).toBeDisabled()
      expect(botones[modulo]).toHaveTextContent('Requiere conexión')
    }
    // En el encabezado (INV-39): Alertas sigue; Reportes y Recomendaciones, desactivados
    expect(screen.getByRole('button', { name: 'Alertas' })).toBeEnabled()
    for (const modulo of ['Reportes', 'Recomendaciones']) {
      expect(screen.getByRole('button', { name: `${modulo}: requiere conexión` })).toBeDisabled()
    }
    expect(screen.getByText(/^Sin conexión$/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Vera necesita conexión' })).toBeDisabled()
    expect(screen.getByText('Vera necesita conexión')).toBeInTheDocument()
    act(() => simularConexion(true))
    expect(screen.getByRole('button', { name: 'Abrir el chat con Vera' })).toBeEnabled()
  })

  it('un módulo que necesita los datos al día lo explica y lleva al Dashboard', async () => {
    simularConexion(false)
    abrir(USUARIOS.adminPrincipal, '/inventario')
    expect(await screen.findByRole('heading', { name: 'Inventario requiere conexión' })).toBeInTheDocument()
  })
})
