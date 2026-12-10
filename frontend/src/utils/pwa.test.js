import { describe, expect, it, vi } from 'vitest'
import {
  CACHE_DATOS, MENSAJE_BORRAR, RUTAS_GUARDADAS, VENCE_SEGUNDOS, borrarDatosGuardados, claveConUsuario,
  esRutaGuardada, usuarioDelToken,
} from './pwa'

// Un token con la carga en base64url, como los del Core API (sin relleno y con - y _ en lugar de + y /)
function bearer(carga) {
  const base64url = btoa(JSON.stringify(carga)).replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_')
  return `Bearer cabecera.${base64url}.firma`
}

describe('reglas de la aplicación instalable (INV-70)', () => {
  it('guarda solo el Dashboard, las Alertas por reglas, el perfil y las sucursales', () => {
    for (const ruta of ['/api/auth/me', '/api/consulta/sucursales', '/api/reportes/kpis', '/api/reportes/tendencias',
      '/api/reportes/ventas/top-productos', '/api/consulta/inventario/resumen', '/api/alertas', '/api/alertas/resumen',
      '/api/consulta/categorias']) {
      expect(esRutaGuardada(ruta)).toBe(true)
    }
    expect(RUTAS_GUARDADAS.size).toBe(9)
    // «Con IA», el chat de Vera, la sesión y los demás módulos van siempre por la red
    for (const ruta of ['/api/alertas/ml', '/api/chat/message', '/api/auth/login', '/api/auth/refresh',
      '/api/consulta/inventario', '/api/reportes/ventas', '/api/ml/recomendaciones/compras']) {
      expect(esRutaGuardada(ruta)).toBe(false)
    }
  })

  it('lo guardado dura 7 días', () => {
    expect(VENCE_SEGUNDOS).toBe(7 * 24 * 3600)
  })

  it('lee el usuario («sub») del token de acceso, en base64url y sin relleno', () => {
    expect(usuarioDelToken(bearer({ sub: '12', rol: 'gerente' }))).toBe('12')
    expect(usuarioDelToken(bearer({ sub: 7, nombre: '¿>>>?' }))).toBe('7')
    expect(usuarioDelToken(bearer({ sub: 3 }).replace('Bearer', 'bearer'))).toBe('3')
  })

  it('sin un token válido no hay usuario, y entonces no se guarda nada', () => {
    expect(usuarioDelToken(undefined)).toBeNull()
    expect(usuarioDelToken('')).toBeNull()
    expect(usuarioDelToken('Basic dXN1YXJpbw==')).toBeNull()
    expect(usuarioDelToken('Bearer sinpuntos')).toBeNull()
    expect(usuarioDelToken('Bearer a.no-es-json.c')).toBeNull()
    expect(usuarioDelToken(bearer({ rol: 'gerente' }))).toBeNull()
    expect(usuarioDelToken(bearer({ sub: '' }))).toBeNull()
  })

  it('la clave de lo guardado lleva el usuario: otra persona nunca encuentra la misma', () => {
    const url = 'https://inventaio.example/api/reportes/kpis?sucursal_id=2'
    expect(claveConUsuario(url, '12')).toBe('https://inventaio.example/api/reportes/kpis?sucursal_id=2&__usuario=12')
    expect(claveConUsuario(url, '12')).not.toBe(claveConUsuario(url, '13'))
  })

  it('al cerrar sesión borra la caché de datos y avisa al service worker', async () => {
    const borrar = vi.fn().mockResolvedValue(true)
    const avisar = vi.fn()
    vi.stubGlobal('caches', { delete: borrar })
    Object.defineProperty(window.navigator, 'serviceWorker', { configurable: true, value: { controller: { postMessage: avisar } } })
    try {
      await borrarDatosGuardados()
    } finally {
      delete window.navigator.serviceWorker
    }
    expect(borrar).toHaveBeenCalledWith(CACHE_DATOS)
    expect(avisar).toHaveBeenCalledWith({ type: MENSAJE_BORRAR })
  })

  it('sin Cache Storage, o si falla, no impide cerrar la sesión', async () => {
    vi.stubGlobal('caches', undefined)
    await expect(borrarDatosGuardados()).resolves.toBeUndefined()
    vi.stubGlobal('caches', { delete: vi.fn().mockRejectedValue(new Error('SecurityError')) })
    await expect(borrarDatosGuardados()).resolves.toBeUndefined()
  })
})
