import { WifiOff } from 'lucide-react'
import useConexion from '../hooks/useConexion'
import { fmtFechaHora } from '../utils/formato'

/**
 * Banner ámbar de INV-70: sin conexión, o con una red tan lenta que se muestra lo guardado. Dice cuándo llegó del
 * servidor lo que se está viendo; la fecha de los datos (la foto) la sigue mostrando cada página.
 */
export default function AvisoConexion() {
  const { enLinea, guardadoEl } = useConexion()
  if (enLinea && !guardadoEl) return null
  const cuando = fmtFechaHora(guardadoEl)
  const titulo = enLinea ? 'Conexión lenta' : 'Sin conexión'
  return (
    <div role="status" className="shrink-0 flex items-center gap-2 px-4 py-2 bg-amber-50 border-b border-amber-200 text-sm text-amber-900">
      <WifiOff className="w-4 h-4 shrink-0" aria-hidden="true" />
      <p className="min-w-0">
        <span className="font-semibold">{titulo}</span>
        {' · '}
        {cuando ? `se muestran los datos guardados el ${cuando}` : 'se muestran los datos guardados'}
      </p>
    </div>
  )
}
