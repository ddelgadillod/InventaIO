import { afterEach, describe, expect, it, vi } from 'vitest'
import { claveABytes, enlaceSeguro, esIosSinInstalar, notificacionDe, soportaPush, suscripcionActual } from './push'
import { CLAVE, quitarPush, simularPush, suscripcionFalsa } from '../test/push'

afterEach(quitarPush)

describe('Push en el navegador (INV-71)', () => {
  it('soporta push solo con service worker, PushManager y Notification', () => {
    expect(soportaPush()).toBe(false)                                   // jsdom no los tiene
    simularPush()
    expect(soportaPush()).toBe(true)
    expect(soportaPush({ navigator: {}, PushManager: {}, Notification: {} })).toBe(false)
  })

  it.each([
    ['iPhone en Safari', { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X)' }, false, true],
    ['iPhone con la aplicación instalada', { userAgent: 'iPhone', standalone: true }, false, false],
    ['iPad que se presenta como Mac', { userAgent: 'Macintosh', platform: 'MacIntel', maxTouchPoints: 5 }, false, true],
    ['iPad instalado (display-mode)', { userAgent: 'iPad' }, true, false],
    ['Android', { userAgent: 'Mozilla/5.0 (Linux; Android 15; Pixel 8) Chrome/131' }, false, false],
    ['Mac de escritorio', { userAgent: 'Macintosh', platform: 'MacIntel', maxTouchPoints: 0 }, false, false],
  ])('%s', (_, navigator, standalone, esperado) => {
    expect(esIosSinInstalar({ navigator, matchMedia: () => ({ matches: standalone }) })).toBe(esperado)
  })

  it('convierte la clave pública a los 65 bytes que pide el navegador', () => {
    const b = claveABytes(CLAVE)
    expect(b).toBeInstanceOf(Uint8Array)
    expect([b.length, b[0]]).toEqual([65, 4])                           // punto sin comprimir
  })

  it.each([
    ['/alertas', '/alertas'], ['/inventario?x=1', '/inventario?x=1'], ['//otro.com', '/'],
    ['https://otro.com', '/'], ['/\\otro.com', '/'], [null, '/'], [undefined, '/'], [42, '/'],
  ])('enlace %s → %s', (enlace, esperado) => {
    expect(enlaceSeguro(enlace)).toBe(esperado)
  })

  it('el resumen reemplaza al anterior; el recordatorio se acumula', () => {
    const resumen = notificacionDe({ titulo: 'InventAI/o', cuerpo: 'Tienes 3 alertas críticas en LA 21',
      enlace: '/alertas', etiqueta: 'resumen-alertas' })
    expect(resumen).toEqual({ titulo: 'InventAI/o', opciones: { body: 'Tienes 3 alertas críticas en LA 21',
      icon: '/icon-192.png', data: { enlace: '/alertas' }, tag: 'resumen-alertas', renotify: true } })
    const recordatorio = notificacionDe({ titulo: 'Conteo', cuerpo: 'Contar el arroz', enlace: '/inventario',
      etiqueta: 'recordatorio' })
    expect(recordatorio.opciones).not.toHaveProperty('tag')
    expect(recordatorio.titulo).toBe('Conteo')
  })

  it.each([
    ['texto suelto', 'hola', { titulo: 'InventAI/o', body: 'hola', enlace: '/' }],
    ['JSON en texto', '{"titulo":"T","cuerpo":"C","enlace":"/alertas"}', { titulo: 'T', body: 'C', enlace: '/alertas' }],
    ['nada', null, { titulo: 'InventAI/o', body: '', enlace: '/' }],
    ['título vacío y enlace externo', { titulo: '  ', cuerpo: 'C', enlace: 'https://x.co' },
      { titulo: 'InventAI/o', body: 'C', enlace: '/' }],
  ])('lo que llega mal formado se muestra igual: %s', (_, datos, esperado) => {
    const { titulo, opciones } = notificacionDe(datos)
    expect({ titulo, body: opciones.body, enlace: opciones.data.enlace }).toEqual(esperado)
  })

  it('la suscripción actual, o null', async () => {
    expect(await suscripcionActual()).toBeNull()                        // sin soporte
    simularPush()
    expect(await suscripcionActual()).toBeNull()
    const s = suscripcionFalsa()
    simularPush({ suscripcion: s })
    expect(await suscripcionActual()).toBe(s)
    window.navigator.serviceWorker.getRegistration = vi.fn().mockRejectedValue(new Error('SecurityError'))
    expect(await suscripcionActual()).toBeNull()
  })
})
