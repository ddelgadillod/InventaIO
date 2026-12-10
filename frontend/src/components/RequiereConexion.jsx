import { WifiOff } from 'lucide-react'
import { useNavigate } from 'react-router'

/**
 * Lo que se ve en Inventario, Reportes, Predicciones y Recomendaciones sin conexión (INV-70): esos módulos
 * necesitan los datos al día y no se guardan. Lleva al Dashboard, que sí funciona sin conexión.
 */
export default function RequiereConexion({ modulo }) {
  const navigate = useNavigate()
  return (
    <div className="p-6 max-w-lg mx-auto mt-10 text-center space-y-3">
      <WifiOff className="w-10 h-10 mx-auto text-slate-400" aria-hidden="true" />
      <h1 className="text-lg font-semibold text-slate-800">{modulo} requiere conexión</h1>
      <p className="text-sm text-slate-600">
        Sin conexión solo están el Dashboard y las Alertas, con los datos guardados la última vez que se abrieron.
      </p>
      <button type="button" onClick={() => navigate('/dashboard')}
        className="px-4 py-2 rounded-lg bg-brand-blue text-white text-sm font-semibold hover:bg-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue focus-visible:ring-offset-2">
        Ir al Dashboard
      </button>
    </div>
  )
}
