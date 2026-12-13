import { useState } from 'react'
import { Link } from 'react-router'
import { MessageSquare, Plus, Trash2 } from 'lucide-react'
import { borrarConversacion, getConversacion, getConversaciones } from '../../api/client'
import { useConsulta } from '../../hooks/useConsulta'
import EstadoConsulta from '../EstadoConsulta'
import { fmtConteo, fmtFechaHora } from '../../utils/formato'

/**
 * INV-37: el historial de conversaciones con Vera, dentro del panel. Lista las guardadas de la más reciente a la más
 * antigua; abrir una la retoma (sus mensajes vuelven al chat y las preguntas siguientes la continúan) y «Borrar» pide
 * confirmación. Si el usuario no guarda sus conversaciones, explica dónde activarlo.
 */
export default function HistorialConversaciones({ guarda, actual, onAbrir, onNueva, onBorrada, onIrACuenta }) {
  const lista = useConsulta(op => getConversaciones(op), [], { activo: guarda })
  const [confirmando, setConfirmando] = useState(null)
  const [ocupada, setOcupada] = useState(null)
  const [error, setError] = useState(null)

  if (!guarda) {
    return (
      <div className="text-sm text-slate-600 space-y-2">
        <p className="font-semibold text-slate-800">Tus conversaciones no se guardan</p>
        <p>
          Para revisarlas y retomarlas después, activa el historial en{' '}
          <Link to="/cuenta" onClick={onIrACuenta} className="underline text-brand-blue">Mi cuenta</Link>.
        </p>
      </div>
    )
  }

  const abrir = async (id) => {
    setOcupada(id)
    setError(null)
    try {
      onAbrir(await getConversacion(id))
    } catch (e) {
      setError(e.status === 404 ? 'Esa conversación ya no existe.' : 'No se pudo abrir la conversación.')
      lista.recargar()
    } finally {
      setOcupada(null)
    }
  }

  const borrar = async (id) => {
    setOcupada(id)
    setError(null)
    try {
      await borrarConversacion(id)
      onBorrada(id)
    } catch (e) {
      if (e.status !== 404) setError('No se pudo borrar la conversación.')
    } finally {
      setOcupada(null)
      setConfirmando(null)
      lista.recargar()
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-slate-800">Historial de conversaciones</h3>
        <button type="button" onClick={onNueva}
          className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-1 rounded-md border border-brand-blue/40 text-brand-blue hover:bg-blue-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue">
          <Plus className="w-3.5 h-3.5" aria-hidden="true" /> Nueva conversación
        </button>
      </div>
      {error && <p role="alert" className="text-xs text-red-700">{error}</p>}
      <EstadoConsulta consulta={lista} alto="h-24" aviso="Cargando el historial…">
        {({ items }) => (items.length === 0 ? (
          <p className="text-sm text-slate-500">Todavía no hay conversaciones guardadas. Se guardan al terminar cada respuesta de Vera.</p>
        ) : (
          <ul aria-label="Conversaciones guardadas" className="divide-y divide-slate-100">
            {items.map(c => (
              <li key={c.id} className="py-2 flex items-start gap-2">
                <MessageSquare className="w-4 h-4 mt-0.5 shrink-0 text-slate-400" aria-hidden="true" />
                <div className="flex-1 min-w-0">
                  <button type="button" onClick={() => abrir(c.id)} disabled={ocupada !== null}
                    aria-current={c.id === actual ? 'true' : undefined}
                    className="block w-full text-left text-sm font-semibold text-slate-800 hover:text-brand-blue truncate disabled:opacity-60 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue rounded">
                    {c.titulo}
                  </button>
                  <p className="text-[11px] text-slate-500">
                    {fmtFechaHora(c.actualizada_en)} · {fmtConteo(c.mensajes, 'mensaje', 'mensajes')}
                    {c.id === actual && ' · abierta'}
                  </p>
                  {confirmando === c.id && (
                    <div role="group" aria-label="Confirmar el borrado" className="mt-1.5 flex flex-wrap items-center gap-2 text-xs">
                      <span className="text-slate-700">¿Borrar esta conversación?</span>
                      <button type="button" onClick={() => borrar(c.id)} disabled={ocupada !== null}
                        className="font-semibold px-2 py-0.5 rounded bg-red-600 text-white hover:bg-red-700 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500">
                        Borrar
                      </button>
                      <button type="button" onClick={() => setConfirmando(null)}
                        className="font-semibold px-2 py-0.5 rounded border border-slate-300 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue">
                        Cancelar
                      </button>
                    </div>
                  )}
                </div>
                {confirmando !== c.id && (
                  <button type="button" onClick={() => setConfirmando(c.id)} disabled={ocupada !== null}
                    aria-label={`Borrar «${c.titulo}»`} title="Borrar"
                    className="p-1 rounded text-slate-400 hover:text-red-600 hover:bg-red-50 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500">
                    <Trash2 className="w-4 h-4" aria-hidden="true" />
                  </button>
                )}
              </li>
            ))}
          </ul>
        ))}
      </EstadoConsulta>
      <p className="text-[11px] text-slate-500">Cada mensaje se borra solo a los 90 días.</p>
    </div>
  )
}
