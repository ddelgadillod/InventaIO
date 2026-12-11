/**
 * InventAI/o — Notificaciones del encabezado (INV-39, H4b)
 * Los recordatorios que el gerente envía llegan aquí: el número de no leídas, la lista al abrir, y al elegir una se
 * marca como leída y lleva a su página. Se consulta al entrar y cada minuto mientras la pestaña está a la vista y con
 * red; sin red se queda con lo último (no se guarda para usar sin conexión).
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Inbox } from 'lucide-react'
import { getNotificaciones, marcarNotificacion, marcarTodasNotificaciones } from '../api/client'
import { fmtFechaHora, textoInsignia } from '../utils/formato'

const CADA_MS = 60_000

export default function CampanaNotificaciones({ onIr }) {
  const [datos, setDatos] = useState(null)
  const [abierto, setAbierto] = useState(false)
  const caja = useRef(null)

  const cargar = useCallback(() => {
    getNotificaciones().then(setDatos).catch(() => { /* sin red o sin sesión: se reintenta en el siguiente minuto */ })
  }, [])

  useEffect(() => {
    cargar()
    const tic = setInterval(() => {
      if (document.visibilityState === 'visible' && navigator.onLine !== false) cargar()
    }, CADA_MS)
    const alVolver = () => { if (document.visibilityState === 'visible') cargar() }
    document.addEventListener('visibilitychange', alVolver)
    return () => {
      clearInterval(tic)
      document.removeEventListener('visibilitychange', alVolver)
    }
  }, [cargar])

  // Se cierra con Escape o con un clic afuera
  useEffect(() => {
    if (!abierto) return undefined
    const afuera = e => { if (!caja.current?.contains(e.target)) setAbierto(false) }
    const escape = e => { if (e.key === 'Escape') setAbierto(false) }
    document.addEventListener('mousedown', afuera)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', afuera)
      document.removeEventListener('keydown', escape)
    }
  }, [abierto])

  const abrir = () => {
    setAbierto(a => !a)
    if (!abierto) cargar()
  }

  const elegir = async n => {
    setAbierto(false)
    if (!n.leida) {
      setDatos(d => d && { ...d, no_leidas: Math.max(0, d.no_leidas - 1),
        items: d.items.map(x => (x.id === n.id ? { ...x, leida: true } : x)) })
      marcarNotificacion(n.id).catch(cargar)
    }
    if (n.enlace) onIr(n.enlace)
  }

  const marcarTodas = async () => {
    setDatos(d => d && { ...d, no_leidas: 0, items: d.items.map(x => ({ ...x, leida: true })) })
    marcarTodasNotificaciones().catch(cargar)
  }

  const sinLeer = datos?.no_leidas ?? 0
  const insignia = textoInsignia(sinLeer)
  return (
    <div ref={caja} className="relative">
      <button type="button" onClick={abrir} aria-haspopup="true" aria-expanded={abierto}
        aria-label={sinLeer ? `Notificaciones: ${sinLeer} sin leer` : 'Notificaciones'}
        className="relative p-2 rounded-lg text-slate-600 hover:bg-slate-100 hover:text-slate-800 transition-colors">
        <Inbox className="w-5 h-5" aria-hidden="true" />
        {insignia && (
          <span aria-hidden="true"
            className="absolute -top-0.5 -right-0.5 min-w-5 h-5 px-1 rounded-full bg-brand-blue text-white text-[10px] font-bold leading-5 text-center">
            {insignia}
          </span>
        )}
      </button>
      {abierto && (
        <div className="absolute right-0 top-full mt-2 w-80 max-w-[calc(100vw-2rem)] z-50 bg-white rounded-xl shadow-lg border border-slate-200">
          <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100">
            <p className="text-sm font-semibold text-slate-800">Notificaciones</p>
            {sinLeer > 0 && (
              <button type="button" onClick={marcarTodas} className="text-xs font-semibold text-brand-blue hover:underline">
                Marcar todas como leídas
              </button>
            )}
          </div>
          {datos?.items?.length ? (
            <ul className="max-h-96 overflow-y-auto divide-y divide-slate-100">
              {datos.items.map(n => (
                <li key={n.id}>
                  <button type="button" onClick={() => elegir(n)}
                    className={`w-full text-left px-4 py-3 hover:bg-slate-50 ${n.leida ? '' : 'bg-blue-50/50'}`}>
                    <p className={`text-sm ${n.leida ? 'text-slate-700' : 'font-semibold text-slate-900'}`}>
                      {!n.leida && <span className="sr-only">Sin leer: </span>}{n.titulo}
                    </p>
                    <p className="text-xs text-slate-600 whitespace-pre-line break-words">{n.mensaje}</p>
                    <p className="mt-1 text-[11px] text-slate-400">De {n.remitente} · {fmtFechaHora(n.creada_en)}</p>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="px-4 py-6 text-sm text-slate-500 text-center">{datos ? 'No tienes notificaciones.' : 'Cargando…'}</p>
          )}
        </div>
      )}
    </div>
  )
}
