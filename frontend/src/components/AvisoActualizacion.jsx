import { RefreshCw } from 'lucide-react'
import { useRegisterSW } from 'virtual:pwa-register/react'

// Cada hora se pregunta si hay una versión nueva, además de al abrir (INV-70)
const REVISAR_CADA_MS = 60 * 60 * 1000

/**
 * «Hay una versión nueva · Actualizar» (INV-70). La versión nueva del service worker queda en espera hasta que la
 * persona elige el momento: así no pierde lo que está viendo, por ejemplo una respuesta de Vera.
 */
export default function AvisoActualizacion() {
  const { needRefresh: [hayNueva], updateServiceWorker } = useRegisterSW({
    onRegisteredSW(_url, registro) {
      if (registro) setInterval(() => registro.update(), REVISAR_CADA_MS)
    },
  })
  if (!hayNueva) return null
  return (
    <div role="alert" className="fixed bottom-24 left-1/2 -translate-x-1/2 z-[70] flex items-center gap-3 pl-4 pr-2 py-2 rounded-xl bg-brand-navydark text-white shadow-lg text-sm">
      <span>Hay una versión nueva</span>
      <button type="button" onClick={() => updateServiceWorker(true)}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white text-brand-navy font-semibold hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-white">
        <RefreshCw className="w-4 h-4" aria-hidden="true" /> Actualizar
      </button>
    </div>
  )
}
