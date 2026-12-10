import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { reiniciarSucursales } from '../hooks/useSucursales'
import { reiniciarConexion } from '../hooks/useConexion'

// jsdom no trae ResizeObserver, que usan las gráficas de recharts
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
}

// INV-70: el registro del service worker es un módulo virtual de vite-plugin-pwa y en jsdom no hay service worker.
// Por defecto no hay versión nueva; las pruebas del aviso cambian la respuesta con vi.mocked(useRegisterSW)
vi.mock('virtual:pwa-register/react', () => ({
  useRegisterSW: vi.fn(() => ({
    needRefresh: [false, () => {}], offlineReady: [false, () => {}], updateServiceWorker: vi.fn(),
  })),
}))

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  localStorage.clear()
  reiniciarSucursales()
  reiniciarConexion()
  // simularConexion define navigator.onLine en el propio objeto: al borrarlo vuelve el de jsdom
  delete window.navigator.onLine
})
