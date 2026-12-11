import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import AccesosEncabezado from './AccesosEncabezado'
import CampanaAlertas from './CampanaAlertas'
import { textoInsignia } from '../utils/formato'
import { rutasDelEncabezado, rutasDelMenu } from '../rutas'
import { simularApi } from '../test/utils'

const RESUMEN = {
  items: [],
  global_: { critica: 3, alta: 12, media: 135, total: 150 },
  por_tipo: { stock_bajo: 100, stock_critico: 50, sin_movimiento: 0 },
  fecha_inventario: '2026-09-30',
}

const accesos = rutasDelEncabezado('gerente')

describe('Rutas del menú y del encabezado (INV-39, H1 y H3)', () => {
  it('el menú lateral queda con Dashboard, Inventario y Predicciones; el encabezado, con las otras tres', () => {
    for (const rol of ['gerente', 'admin_sucursal', 'admin_bodega']) {
      expect(rutasDelMenu(rol).map(r => r.label)).toEqual(['Dashboard', 'Inventario', 'Predicciones'])
      expect(rutasDelEncabezado(rol).map(r => r.label)).toEqual(['Alertas', 'Reportes', 'Recomendaciones'])
    }
  })
})

describe('CampanaAlertas (INV-39, H1)', () => {
  it('la insignia cabe en dos cifras', () => {
    expect(textoInsignia(0)).toBeNull()
    expect(textoInsignia(undefined)).toBeNull()
    expect(textoInsignia(7)).toBe('7')
    expect(textoInsignia(99)).toBe('99')
    expect(textoInsignia(150)).toBe('99+')
  })

  it('muestra el número, el resumen al pasar el mouse y lleva a Alertas al hacer clic', async () => {
    simularApi({ 'GET /api/alertas/resumen': { body: RESUMEN } })
    const onIr = vi.fn()
    render(<CampanaAlertas onIr={onIr} />)
    const campana = await screen.findByRole('button', { name: 'Alertas: 150 activas' })
    expect(campana).toHaveTextContent('99+')

    await userEvent.hover(campana)
    const resumen = screen.getByRole('tooltip')
    expect(resumen).toHaveTextContent('150 alertas activas')
    expect(within(resumen).getByText('Crítica').nextSibling).toHaveTextContent('3')
    expect(within(resumen).getByText('Stock bajo').nextSibling).toHaveTextContent('100')
    expect(within(resumen).queryByText('Sin movimiento')).not.toBeInTheDocument()  // en 0, no se lista
    expect(campana).toHaveAttribute('aria-describedby', resumen.id)

    await userEvent.unhover(campana)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    await userEvent.click(campana)
    expect(onIr).toHaveBeenCalledOnce()
  })

  it('con el foco del teclado también muestra el resumen, y Escape lo cierra', async () => {
    simularApi({ 'GET /api/alertas/resumen': { body: RESUMEN } })
    render(<CampanaAlertas onIr={() => {}} />)
    await screen.findByRole('button', { name: 'Alertas: 150 activas' })
    await userEvent.tab()
    expect(screen.getByRole('tooltip')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
  })

  it('si el resumen no llega, la campana sigue llevando a Alertas, sin número', async () => {
    simularApi({ 'GET /api/alertas/resumen': { status: 500, body: { detail: 'falla' } } })
    const onIr = vi.fn()
    render(<CampanaAlertas onIr={onIr} />)
    const campana = screen.getByRole('button', { name: 'Alertas' })
    await userEvent.hover(campana)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    await userEvent.click(campana)
    expect(onIr).toHaveBeenCalledOnce()
  })
})

describe('AccesosEncabezado (INV-39, H3)', () => {
  it('en pantalla ancha, Reportes y Recomendaciones son botones con su nombre, y la actual se marca', async () => {
    simularApi({ 'GET /api/alertas/resumen': { body: RESUMEN } })
    const onIr = vi.fn()
    render(<AccesosEncabezado rutas={accesos} actual="/reportes" onIr={onIr} />)
    const barra = screen.getByRole('navigation', { name: 'Accesos rápidos' })
    expect(within(barra).getByRole('button', { name: 'Reportes' })).toHaveAttribute('aria-current', 'page')
    await userEvent.click(within(barra).getByRole('button', { name: 'Recomendaciones' }))
    expect(onIr).toHaveBeenCalledWith('/recomendaciones')
    await userEvent.click(await within(barra).findByRole('button', { name: 'Alertas: 150 activas' }))
    expect(onIr).toHaveBeenCalledWith('/alertas')
  })

  it('en pantalla angosta van en el menú «Más», que se cierra con Escape', async () => {
    simularApi({ 'GET /api/alertas/resumen': { body: RESUMEN } })
    const onIr = vi.fn()
    render(<AccesosEncabezado rutas={accesos} actual="/dashboard" ancha={false} onIr={onIr} />)
    expect(screen.queryByRole('button', { name: 'Reportes' })).not.toBeInTheDocument()
    const mas = screen.getByRole('button', { name: 'Más' })
    expect(mas).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(mas)
    expect(mas).toHaveAttribute('aria-expanded', 'true')
    await userEvent.keyboard('{Escape}')
    expect(mas).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(mas)
    await userEvent.click(screen.getByRole('button', { name: 'Reportes' }))
    expect(onIr).toHaveBeenCalledWith('/reportes')
    expect(screen.queryByRole('button', { name: 'Recomendaciones' })).not.toBeInTheDocument()  // se cerró
  })

  it('sin conexión, Reportes y Recomendaciones quedan desactivados y Alertas sigue', async () => {
    simularApi({ 'GET /api/alertas/resumen': { body: RESUMEN } })
    const { unmount } = render(<AccesosEncabezado rutas={accesos} actual="/dashboard" enLinea={false} onIr={() => {}} />)
    expect(screen.getByRole('button', { name: 'Reportes: requiere conexión' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Recomendaciones: requiere conexión' })).toBeDisabled()
    expect(await screen.findByRole('button', { name: 'Alertas: 150 activas' })).toBeEnabled()
    unmount()

    render(<AccesosEncabezado rutas={accesos} actual="/dashboard" ancha={false} enLinea={false} onIr={() => {}} />)
    await userEvent.click(screen.getByRole('button', { name: 'Más' }))
    const reportes = screen.getByRole('button', { name: /Reportes/ })
    expect(reportes).toBeDisabled()
    expect(reportes).toHaveTextContent('Requiere conexión')
  })

  it('sin rutas en el encabezado no dibuja nada', () => {
    const { container } = render(<AccesosEncabezado rutas={[]} onIr={() => {}} />)
    expect(container).toBeEmptyDOMElement()
  })
})
