import { describe, expect, it } from 'vitest'
import { tarjetasDeResumen } from './resumenVera'

const KPIS = { productos_en_riesgo: 1301, stock_valorizado: 1017700000 }
const ALERTAS = { global_: { critica: 1250, alta: 409, media: 2905, total: 4564 }, fecha_inventario: '2026-09-30' }

describe('tarjetasDeResumen (INV-39, H5)', () => {
  it('arma las cuatro tarjetas con el tono de cada cifra, sin ventas', () => {
    const t = tarjetasDeResumen(KPIS, ALERTAS)
    expect(t.map(x => x.etiqueta)).toEqual(['Alertas críticas', 'Alertas altas', 'Productos en riesgo', 'Stock valorizado'])
    expect(t[0]).toMatchObject({ valor: '1.250', tono: 'critico', detalle: 'de 4.564 activas' })
    expect(t[1]).toMatchObject({ valor: '409', tono: 'atencion' })
    expect(t[2]).toMatchObject({ valor: '1.301', tono: 'atencion' })
    expect(t[3].tono).toBe('neutro')
    expect(t[3].valor).toMatch(/^\$/)
  })

  it('en cero el tono es «ok», y sin una de las consultas arma solo la otra', () => {
    const t = tarjetasDeResumen({ productos_en_riesgo: 0, stock_valorizado: 0 }, { global_: { critica: 0, alta: 0, total: 0 } })
    expect(t.slice(0, 3).map(x => x.tono)).toEqual(['ok', 'ok', 'ok'])
    expect(tarjetasDeResumen(null, ALERTAS)).toHaveLength(2)
    expect(tarjetasDeResumen(KPIS, null)).toHaveLength(2)
    expect(tarjetasDeResumen(null, null)).toEqual([])
  })
})
