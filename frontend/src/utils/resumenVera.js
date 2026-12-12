/**
 * InventAI/o — Las tarjetas del resumen al abrir Vera (INV-39, H5)
 * Las mismas cifras del Dashboard, con el formato de las tarjetas de sus respuestas (TarjetasDatos, contrato v1.2): el
 * valor ya formateado en es-CO y un tono que acompaña a la etiqueta. Las ventas no van: el administrador de bodega no
 * las ve en el Dashboard.
 */
import { fmtMonedaCorta, fmtNumero } from './formato'

export function tarjetasDeResumen(kpis, alertas) {
  const tarjetas = []
  const g = alertas?.global_
  if (g) {
    tarjetas.push({ etiqueta: 'Alertas críticas', valor: fmtNumero(g.critica ?? 0), tono: g.critica ? 'critico' : 'ok',
      detalle: `de ${fmtNumero(g.total ?? 0)} activas` })
    tarjetas.push({ etiqueta: 'Alertas altas', valor: fmtNumero(g.alta ?? 0), tono: g.alta ? 'atencion' : 'ok' })
  }
  if (kpis) {
    const riesgo = kpis.productos_en_riesgo ?? 0
    tarjetas.push({ etiqueta: 'Productos en riesgo', valor: fmtNumero(riesgo), tono: riesgo ? 'atencion' : 'ok' })
    tarjetas.push({ etiqueta: 'Stock valorizado', valor: fmtMonedaCorta(kpis.stock_valorizado ?? 0), tono: 'neutro' })
  }
  return tarjetas
}
