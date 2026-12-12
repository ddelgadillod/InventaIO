/**
 * InventAI/o — Campana de alertas del encabezado (INV-39, H1)
 * El número de alertas activas del alcance del rol, su resumen por urgencia y tipo al pasar el mouse o con el foco, y
 * la página Alertas al hacer clic. Lee GET /api/alertas/resumen, la misma consulta de la página, con los permisos del
 * rol y su caché. La aplicación instalable la guarda (INV-70): sin red, muestra lo último guardado.
 */
import { useId, useState } from 'react'
import { Bell } from 'lucide-react'
import { getAlertasResumen } from '../api/client'
import { useConsulta } from '../hooks/useConsulta'
import { TIPOS_ALERTA, URGENCIAS } from '../utils/etiquetas'
import { fmtFecha, fmtNumero, textoInsignia } from '../utils/formato'

const COLOR_URGENCIA = { critica: 'text-red-700', alta: 'text-amber-700', media: 'text-blue-700' }

export default function CampanaAlertas({ activa = false, onIr }) {
  const { datos } = useConsulta(op => getAlertasResumen(null, op), [])
  const [abierto, setAbierto] = useState(false)
  const idResumen = useId()
  const total = datos?.global_?.total
  const insignia = textoInsignia(total)
  const nombre = total == null ? 'Alertas' : `Alertas: ${fmtNumero(total)} activas`
  const tipos = Object.entries(datos?.por_tipo ?? {}).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1])
  const verResumen = abierto && datos?.global_

  return (
    <div className="relative" onMouseEnter={() => setAbierto(true)} onMouseLeave={() => setAbierto(false)}>
      <button
        type="button"
        onClick={() => { setAbierto(false); onIr() }}
        onFocus={() => setAbierto(true)}
        onBlur={() => setAbierto(false)}
        onKeyDown={e => { if (e.key === 'Escape') setAbierto(false) }}
        aria-label={nombre}
        aria-describedby={verResumen ? idResumen : undefined}
        aria-current={activa ? 'page' : undefined}
        className={`relative p-2 rounded-lg transition-colors
          ${activa ? 'bg-blue-50 text-brand-blue' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-800'}`}
      >
        <Bell className="w-5 h-5" aria-hidden="true" />
        {insignia && (
          <span aria-hidden="true"
            className="absolute -top-0.5 -right-0.5 min-w-5 h-5 px-1 rounded-full bg-red-600 text-white text-[10px] font-bold leading-5 text-center">
            {insignia}
          </span>
        )}
      </button>
      {verResumen && (
        <div id={idResumen} role="tooltip"
          className="absolute right-0 top-full mt-2 w-64 z-50 bg-white rounded-xl shadow-lg border border-slate-200 p-4 text-sm">
          <p className="font-semibold text-slate-800">{fmtNumero(total)} alertas activas</p>
          {datos.fecha_inventario && (
            <p className="text-xs text-slate-500">Inventario al {fmtFecha(datos.fecha_inventario)}</p>
          )}
          <ul className="mt-3 space-y-1">
            {Object.entries(URGENCIAS).map(([clave, etiqueta]) => (
              <li key={clave} className="flex justify-between">
                <span className={COLOR_URGENCIA[clave]}>{etiqueta}</span>
                <span className="font-medium text-slate-700">{fmtNumero(datos.global_[clave] ?? 0)}</span>
              </li>
            ))}
          </ul>
          {tipos.length > 0 && (
            <ul className="mt-3 pt-3 border-t border-slate-100 space-y-1">
              {tipos.map(([tipo, n]) => (
                <li key={tipo} className="flex justify-between text-slate-600">
                  <span>{TIPOS_ALERTA[tipo] ?? tipo}</span>
                  <span>{fmtNumero(n)}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-slate-400">Clic para ver Alertas</p>
        </div>
      )}
    </div>
  )
}
