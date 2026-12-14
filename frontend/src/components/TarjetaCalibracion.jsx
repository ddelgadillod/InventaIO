import { useEffect, useRef } from 'react'
import { getCalibracion } from '../api/client'
import { useConsulta } from '../hooks/useConsulta'
import EstadoConsulta from './EstadoConsulta'
import { fmtDecimal, fmtFecha, fmtPeriodo } from '../utils/formato'
import { etiquetaDe, RAMAS_MODELO } from '../utils/etiquetas'

/**
 * Calibración del pronóstico (INV-73, deseable; solo el gerente). La cobertura del límite de negocio frente al objetivo de
 * cada rama del modelo en el último mes con ventas, con el semáforo de la regla. El primer cálculo tras datos nuevos
 * tarda alrededor de un minuto: mientras tanto la tarjeta vuelve a consultar cada 10 s, hasta 5 minutos.
 */
export const ESPERA_MS = 10_000
export const MAX_ESPERAS = 30

const TARJETA = 'bg-white p-4 rounded-xl shadow-xs border border-slate-100'
// El color acompaña al texto del estado, nunca lo reemplaza
const ESTADOS = {
  dentro: { texto: 'Dentro', tono: 'bg-green-50 text-green-700 border-green-200' },
  limite: { texto: 'En el límite', tono: 'bg-amber-50 text-amber-700 border-amber-200' },
  fuera: { texto: 'Fuera', tono: 'bg-red-50 text-red-700 border-red-200' },
  insuficiente: { texto: 'Insuficiente', tono: 'bg-slate-50 text-slate-600 border-slate-200' },
}
const ESTRATOS = {
  cabeza: 'los de más venta',
  medio: 'los de venta media',
  cola: 'los de menos venta',
}
const pct = x => `${fmtDecimal(x * 100, 1)} %`

export default function TarjetaCalibracion() {
  const consulta = useConsulta(op => getCalibracion(op), [])
  const esperas = useRef(0)
  const { datos, recargar } = consulta
  const calculando = datos?.estado_calculo === 'calculando'

  useEffect(() => {
    if (!calculando || esperas.current >= MAX_ESPERAS) return undefined
    const t = setTimeout(() => { esperas.current += 1; recargar() }, ESPERA_MS)
    return () => clearTimeout(t)
  }, [calculando, datos, recargar])

  return (
    <section aria-label="Calibración del pronóstico" className="space-y-3">
      <h3 className="text-sm font-bold text-slate-700">Calibración del pronóstico</h3>
      <EstadoConsulta consulta={consulta} alto="h-24" aviso="Consultando la calibración…">
        {d => <Contenido respuesta={d} agotado={esperas.current >= MAX_ESPERAS} />}
      </EstadoConsulta>
    </section>
  )
}

function Contenido({ respuesta, agotado }) {
  if (respuesta.estado_calculo === 'calculando') {
    return (
      <p className={`${TARJETA} text-sm text-slate-600`} role="status">
        {agotado
          ? 'La calibración sigue calculándose. Vuelve a abrir Predicciones en unos minutos.'
          : 'Calculando la calibración del último mes con ventas. Tarda alrededor de un minuto.'}
      </p>
    )
  }
  if (respuesta.estado_calculo === 'error' || !respuesta.resultado) {
    return (
      <p className={`${TARJETA} text-sm text-slate-600`}>
        No se pudo calcular la calibración{respuesta.detalle ? ` (${respuesta.detalle})` : ''}. Se intenta otra vez en
        unos minutos.
      </p>
    )
  }
  return <Resultado r={respuesta.resultado} />
}

function Estado({ estado }) {
  const { texto, tono } = ESTADOS[estado] ?? ESTADOS.insuficiente
  return (
    <span className={`inline-block px-2 py-0.5 text-xs font-bold rounded-full border whitespace-nowrap ${tono}`}>
      {texto}
    </span>
  )
}

function Resultado({ r }) {
  const ramas = r.grupos.filter(g => g.estrato === null)
  const estratosConAviso = r.grupos.filter(g => g.estrato !== null && (g.estado === 'fuera' || g.estado === 'limite'))
  return (
    <div className={TARJETA}>
      <p className="text-xs text-slate-500">
        Cuánto de lo vendido quedó por debajo del límite de negocio, frente a lo que busca cada tipo de demanda, en las
        ventanas que terminaron en {fmtPeriodo(r.mes_evaluado)} ({r.origenes.n} fechas de pronóstico; ventas al{' '}
        {fmtFecha(r.fecha_datos)}{r.fuente === 'guardadas' ? '; con las predicciones guardadas' : ''}).
      </p>
      <ul className="mt-3 divide-y divide-slate-100">
        {ramas.map(g => (
          <li key={g.rama} className="py-2 flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-semibold text-slate-800">{etiquetaDe(RAMAS_MODELO, g.rama)}</span>
            <span className="flex items-center gap-2 text-sm text-slate-600">
              {pct(g.cobertura)} <span className="text-xs text-slate-400">objetivo {pct(g.objetivo)}</span>
              <Estado estado={g.estado} />
            </span>
          </li>
        ))}
      </ul>
      {estratosConAviso.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-slate-600" aria-label="Grupos con aviso">
          {estratosConAviso.map(g => (
            <li key={`${g.rama}-${g.estrato}`}>
              {etiquetaDe(RAMAS_MODELO, g.rama)}, {ESTRATOS[g.estrato] ?? g.estrato}: {pct(g.cobertura)} frente a{' '}
              {pct(g.objetivo)} · <Estado estado={g.estado} />
            </li>
          ))}
        </ul>
      )}
      {r.acciones.map(a => (
        <p key={a.rama} className="mt-2 text-xs text-slate-600">
          <span className="font-semibold">Acción registrada para {etiquetaDe(RAMAS_MODELO, a.rama).toLowerCase()}:</span>{' '}
          {a.accion}.
        </p>
      ))}
    </div>
  )
}
