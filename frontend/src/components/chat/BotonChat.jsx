import Vera from './Vera'
import useChatPanel, { ID_BOTON_VERA } from '../../hooks/useChatPanel'
import useConexion from '../../hooks/useConexion'

// Botón flotante: el ícono de Vera sobre el azul marino; con el panel abierto se oculta.
// INV-70: sin conexión queda deshabilitado y lo dice, porque Vera consulta el Core API y el modelo en la nube
export default function BotonChat() {
  const { abierto, abrir, ocupado } = useChatPanel()
  const { enLinea } = useConexion()
  if (abierto) return null
  if (!enLinea) {
    return (
      <div className="fixed bottom-5 right-5 z-30 flex items-center gap-2">
        <span className="px-3 py-1.5 rounded-full bg-white border border-slate-200 shadow text-xs font-medium text-slate-600">
          Vera necesita conexión
        </span>
        <button id={ID_BOTON_VERA} type="button" disabled aria-label="Vera necesita conexión"
          className="w-14 h-14 rounded-full bg-brand-navy/50 shadow-lg flex items-center justify-center cursor-not-allowed">
          <Vera variante="icono-oscuro" className="w-9 h-9 opacity-60" titulo="" />
        </button>
      </div>
    )
  }
  return (
    <button
      id={ID_BOTON_VERA}
      type="button"
      onClick={abrir}
      aria-label="Abrir el chat con Vera"
      aria-keyshortcuts="Alt+V"
      title="Abrir el chat con Vera (Alt+V)"
      className="fixed bottom-5 right-5 z-30 w-14 h-14 rounded-full bg-brand-navy hover:bg-brand-navydark active:bg-brand-navydark shadow-lg flex items-center justify-center focus:outline-none focus-visible:ring-4 focus-visible:ring-brand-blue/40"
    >
      <Vera variante="icono-oscuro" pensando={ocupado} className="w-9 h-9" titulo="" />
    </button>
  )
}
