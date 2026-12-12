/**
 * InventAI/o — Resumen al abrir Vera (INV-39, H5)
 * Antes de la primera pregunta, Vera muestra las cifras del alcance del rol con las tarjetas de sus respuestas: las
 * alertas críticas y altas, los productos en riesgo y el stock valorizado. Son las consultas del Dashboard, con sus
 * permisos y su caché. Si no llegan, no se muestra nada: el saludo y las preguntas rápidas siguen.
 */
import { useAuth } from '../../api/AuthContext'
import { getAlertasResumen, getKPIs } from '../../api/client'
import { useConsulta } from '../../hooks/useConsulta'
import { fmtFecha } from '../../utils/formato'
import { tarjetasDeResumen } from '../../utils/resumenVera'
import TarjetasDatos from './TarjetasDatos'

export default function ResumenInicio({ activo = true }) {
  const { user } = useAuth()
  const kpis = useConsulta(op => getKPIs(null, op), [], { activo })
  const alertas = useConsulta(op => getAlertasResumen(null, op), [], { activo })
  if (!activo) return null
  if (kpis.cargando || alertas.cargando) {
    return <p role="status" className="text-xs text-slate-400">Preparando tu resumen…</p>
  }
  const tarjetas = tarjetasDeResumen(kpis.datos, alertas.datos)
  if (!tarjetas.length) return null
  const alcance = user?.rol === 'admin_sucursal' ? user?.sucursal_nombre : 'todas las ubicaciones'
  const fecha = alertas.datos?.fecha_inventario
  return (
    <section aria-label="Tu resumen" className="@container rounded-xl border border-slate-200 bg-slate-50/60 p-3">
      <p className="text-xs font-semibold text-slate-500">Tu resumen{alcance ? ` · ${alcance}` : ''}</p>
      <TarjetasDatos tarjetas={tarjetas} />
      {fecha && <p className="mt-1.5 text-[11px] text-slate-400">Inventario al {fmtFecha(fecha)}</p>}
    </section>
  )
}
