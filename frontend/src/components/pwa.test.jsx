import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { useRegisterSW } from 'virtual:pwa-register/react'
import AvisoConexion from './AvisoConexion'
import AvisoActualizacion from './AvisoActualizacion'
import RequiereConexion from './RequiereConexion'
import { informarRespuesta } from '../hooks/useConexion'
import { simularConexion } from '../test/utils'

const GUARDADO = 'Wed, 03 Dec 2026 21:20:00 GMT' // 16:20 en Colombia

describe('aviso de conexión (INV-70)', () => {
  it('con conexión y datos de la red no se muestra', () => {
    const { container } = render(<AvisoConexion />)
    expect(container).toBeEmptyDOMElement()
  })

  it('sin conexión dice cuándo llegaron los datos que se ven', () => {
    render(<AvisoConexion />)
    act(() => {
      simularConexion(false)
      informarRespuesta(GUARDADO)
    })
    expect(screen.getByRole('status')).toHaveTextContent('Sin conexión · se muestran los datos guardados el 3 dic 2026, 16:20')
  })

  it('sin conexión y sin una fecha conocida, lo dice sin fecha', () => {
    render(<AvisoConexion />)
    act(() => simularConexion(false))
    expect(screen.getByRole('status')).toHaveTextContent('Sin conexión · se muestran los datos guardados')
  })

  it('con la red tan lenta que sale lo guardado, avisa que la conexión es lenta', () => {
    render(<AvisoConexion />)
    act(() => informarRespuesta(GUARDADO))
    expect(screen.getByRole('status')).toHaveTextContent('Conexión lenta · se muestran los datos guardados el 3 dic 2026')
  })
})

describe('aviso de versión nueva (INV-70)', () => {
  it('sin versión nueva no se muestra', () => {
    const { container } = render(<AvisoActualizacion />)
    expect(container).toBeEmptyDOMElement()
  })

  it('con una versión nueva, «Actualizar» activa el service worker en espera y recarga', async () => {
    const actualizar = vi.fn()
    vi.mocked(useRegisterSW).mockReturnValue({ needRefresh: [true, vi.fn()], offlineReady: [false, vi.fn()], updateServiceWorker: actualizar })
    render(<AvisoActualizacion />)
    expect(screen.getByRole('alert')).toHaveTextContent('Hay una versión nueva')
    await userEvent.click(screen.getByRole('button', { name: 'Actualizar' }))
    expect(actualizar).toHaveBeenCalledWith(true)
    vi.mocked(useRegisterSW).mockRestore()
  })

  it('al registrarse, pregunta cada hora si hay una versión nueva', () => {
    vi.useFakeTimers()
    render(<AvisoActualizacion />)
    const { onRegisteredSW } = vi.mocked(useRegisterSW).mock.lastCall[0]
    const registro = { update: vi.fn() }
    onRegisteredSW('/sw.js', registro)
    onRegisteredSW('/sw.js', undefined)
    vi.advanceTimersByTime(60 * 60 * 1000)
    expect(registro.update).toHaveBeenCalledTimes(1)
  })
})

describe('módulo que requiere conexión (INV-70)', () => {
  it('lo explica y lleva al Dashboard', async () => {
    render(
      <MemoryRouter initialEntries={['/inventario']}>
        <Routes>
          <Route path="/inventario" element={<RequiereConexion modulo="Inventario" />} />
          <Route path="/dashboard" element={<p>pantalla del Dashboard</p>} />
        </Routes>
      </MemoryRouter>,
    )
    expect(screen.getByRole('heading', { name: 'Inventario requiere conexión' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Ir al Dashboard' }))
    expect(screen.getByText('pantalla del Dashboard')).toBeInTheDocument()
  })
})
