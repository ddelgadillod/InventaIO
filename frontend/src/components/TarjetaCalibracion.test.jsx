import { act, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import TarjetaCalibracion, { ESPERA_MS, MAX_ESPERAS } from './TarjetaCalibracion'
import { renderConUsuario, simularApi } from '../test/utils'

// La forma de GET /api/ml/calibracion (INV-73), con cifras de ejemplo
const grupo = (rama, estrato, cobertura, objetivo, estado, filas = 1000) => ({
  rama, estrato, filas, cobertura, objetivo, desvio: Number((cobertura - objetivo).toFixed(4)), estado,
})
const RESULTADO = {
  mes_evaluado: '2026-09', fecha_datos: '2026-09-30', fuente: 'reconstruidas',
  origenes: { n: 6, desde: '2026-08-21', hasta: '2026-09-15', horizonte: 15 },
  estado: 'fuera', fuera: 1, calculado_en: '2026-12-12T20:00:00+00:00',
  acciones: [{ rama: 'intermitente', accion: 'reestimar el ajuste por estrato, sin tocar el modelo' }],
  grupos: [
    grupo('intermitente', null, 0.885, 0.893, 'dentro'),
    grupo('intermitente', 'cabeza', 0.83, 0.893, 'fuera'),
    grupo('intermitente', 'cola', 0.888, 0.893, 'dentro'),
    grupo('suave_no_perecedero', null, 0.933, 0.893, 'limite', 254),
    grupo('suave_perecedero', null, 0.16, 0.167, 'insuficiente', 168),
  ],
}
const LISTO = { estado_calculo: 'listo', resultado: RESULTADO, detalle: null }
const CALCULANDO = { estado_calculo: 'calculando', resultado: null, detalle: null }

afterEach(() => vi.useRealTimers())

describe('TarjetaCalibracion (INV-73)', () => {
  it('muestra la cobertura de cada rama con su estado, los grupos con aviso y la acción registrada', async () => {
    simularApi({ 'GET /api/ml/calibracion': { body: LISTO } })
    renderConUsuario(<TarjetaCalibracion />)
    const tarjeta = await screen.findByRole('region', { name: 'Calibración del pronóstico' })
    expect(await within(tarjeta).findByText(/ventanas que terminaron en sep 2026 \(6 fechas de pronóstico; ventas al 30 sep 2026\)/))
      .toBeInTheDocument()
    const filas = within(tarjeta).getAllByRole('listitem')
    expect(filas[0]).toHaveTextContent(/Demanda intermitente.*88,5 %.*objetivo 89,3 %.*Dentro/)
    expect(filas[1]).toHaveTextContent(/Demanda estable.*93,3 %.*objetivo 89,3 %.*En el límite/)
    expect(filas[2]).toHaveTextContent(/perecedero.*16,0 %.*objetivo 16,7 %.*Insuficiente/)
    const avisos = within(tarjeta).getByRole('list', { name: 'Grupos con aviso' })
    expect(within(avisos).getAllByRole('listitem')).toHaveLength(1)
    expect(avisos).toHaveTextContent('Demanda intermitente, los de más venta: 83,0 % frente a 89,3 % · Fuera')
    expect(tarjeta).toHaveTextContent('Acción registrada para demanda intermitente: reestimar el ajuste por estrato, sin tocar el modelo.')
  })

  it('con las predicciones guardadas lo dice', async () => {
    simularApi({ 'GET /api/ml/calibracion': { body: { ...LISTO, resultado: { ...RESULTADO, fuente: 'guardadas' } } } })
    renderConUsuario(<TarjetaCalibracion />)
    expect(await screen.findByText(/con las predicciones guardadas/)).toBeInTheDocument()
  })

  it('mientras calcula, vuelve a consultar cada 10 s hasta tener el resultado', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let respuestas = 0
    const api = simularApi({ 'GET /api/ml/calibracion': () => ({ body: ++respuestas < 3 ? CALCULANDO : LISTO }) })
    renderConUsuario(<TarjetaCalibracion />)
    expect(await screen.findByText(/Calculando la calibración del último mes con ventas/)).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(ESPERA_MS))
    await act(() => vi.advanceTimersByTimeAsync(ESPERA_MS))
    expect(await screen.findByRole('list', { name: 'Grupos con aviso' })).toBeInTheDocument()
    expect(api.llamadas.filter(l => l.ruta === '/api/ml/calibracion')).toHaveLength(3)
    await act(() => vi.advanceTimersByTimeAsync(ESPERA_MS * 3))
    expect(api.llamadas.filter(l => l.ruta === '/api/ml/calibracion')).toHaveLength(3)    // listo: deja de consultar
  })

  it('deja de consultar después de 5 minutos y lo avisa', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const api = simularApi({ 'GET /api/ml/calibracion': { body: CALCULANDO } })
    renderConUsuario(<TarjetaCalibracion />)
    await screen.findByText(/Calculando la calibración/)
    for (let i = 0; i < MAX_ESPERAS + 2; i += 1) await act(() => vi.advanceTimersByTimeAsync(ESPERA_MS))
    expect(api.llamadas.filter(l => l.ruta === '/api/ml/calibracion')).toHaveLength(MAX_ESPERAS + 1)
    expect(await screen.findByText(/sigue calculándose/)).toBeInTheDocument()
  })

  it('un error del cálculo se explica sin romper la página', async () => {
    simularApi({ 'GET /api/ml/calibracion': { body: { estado_calculo: 'error', resultado: null, detalle: 'LookupError: x' } } })
    renderConUsuario(<TarjetaCalibracion />)
    expect(await screen.findByText(/No se pudo calcular la calibración \(LookupError: x\)/)).toBeInTheDocument()
  })
})
