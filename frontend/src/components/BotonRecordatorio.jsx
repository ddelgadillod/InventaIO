/**
 * InventAI/o — «Enviar recordatorio» desde una alerta (INV-39, H4b), solo para el gerente
 * Abre el formulario dirigido a la ubicación de la alerta, con el producto, la urgencia y el detalle ya escritos, y
 * con Alertas como la página a la que lleva.
 */
import { useState } from 'react'
import { Send } from 'lucide-react'
import { useAuth } from '../api/AuthContext'
import FormRecordatorio from './FormRecordatorio'
import { URGENCIAS, etiquetaTipoAlerta } from '../utils/etiquetas'

export default function BotonRecordatorio({ alerta, className = '' }) {
  const { user } = useAuth()
  const [abierto, setAbierto] = useState(false)
  if (user?.rol !== 'gerente' || !alerta?.id_sucursal) return null
  const producto = alerta.nombre_producto ?? alerta.codigo_item
  const inicial = {
    para: 'sucursal', id_sucursal: String(alerta.id_sucursal), enlace: '/alertas',
    titulo: `Alerta ${(URGENCIAS[alerta.urgencia] ?? alerta.urgencia ?? '').toLowerCase()}: ${producto}`.slice(0, 120),
    mensaje: `${alerta.sucursal} · ${etiquetaTipoAlerta(alerta.tipo)}: ${alerta.detalle ?? ''}`.trim().slice(0, 1000),
  }
  return (
    <>
      <button type="button" onClick={() => setAbierto(true)} aria-label={`Enviar un recordatorio sobre ${producto}`}
        title="Enviar un recordatorio a la ubicación"
        className={`p-2 rounded-lg text-slate-500 hover:text-brand-blue hover:bg-white/60 ${className}`}>
        <Send className="w-4 h-4" aria-hidden="true" />
      </button>
      {abierto && <FormRecordatorio inicial={inicial} onCerrar={() => setAbierto(false)} />}
    </>
  )
}
