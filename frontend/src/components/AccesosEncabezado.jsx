/**
 * InventAI/o — Accesos del encabezado (INV-39, H1 y H3)
 * Alertas (la campana), Reportes y Recomendaciones salen del menú lateral y van arriba a la derecha (rutas.js,
 * `encabezado`). En pantallas angostas, Reportes y Recomendaciones van en un menú «Más» para no apretar el encabezado.
 * Sin conexión, los que necesitan red quedan desactivados, como en el menú lateral (INV-70).
 */
import { useEffect, useRef, useState } from 'react'
import { MoreHorizontal } from 'lucide-react'
import CampanaAlertas from './CampanaAlertas'

const ALERTAS = '/alertas'

function BotonAcceso({ ruta: { path, label, icon: Icon }, activa, desactivado, onIr }) {
  const nombre = desactivado ? `${label}: requiere conexión` : label
  return (
    <button
      type="button"
      onClick={() => onIr(path)}
      disabled={desactivado}
      aria-label={nombre}
      title={nombre}
      aria-current={activa ? 'page' : undefined}
      className={`p-2 rounded-lg transition-colors
        ${desactivado ? 'text-slate-300 cursor-not-allowed'
          : activa ? 'bg-blue-50 text-brand-blue' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-800'}`}
    >
      <Icon className="w-5 h-5" aria-hidden="true" />
    </button>
  )
}

function MenuMas({ rutas, actual, enLinea, onIr }) {
  const [abierto, setAbierto] = useState(false)
  const caja = useRef(null)
  const activa = rutas.some(r => r.path === actual)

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

  return (
    <div ref={caja} className="relative">
      <button
        type="button"
        onClick={() => setAbierto(a => !a)}
        aria-label="Más"
        aria-haspopup="true"
        aria-expanded={abierto}
        className={`p-2 rounded-lg transition-colors
          ${activa ? 'bg-blue-50 text-brand-blue' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-800'}`}
      >
        <MoreHorizontal className="w-5 h-5" aria-hidden="true" />
      </button>
      {abierto && (
        <ul className="absolute right-0 top-full mt-2 w-56 z-50 bg-white rounded-xl shadow-lg border border-slate-200 py-2">
          {rutas.map(({ path, label, icon: Icon, sinConexion }) => {
            const desactivado = !enLinea && !sinConexion
            return (
              <li key={path}>
                <button
                  type="button"
                  disabled={desactivado}
                  onClick={() => { setAbierto(false); onIr(path) }}
                  aria-current={path === actual ? 'page' : undefined}
                  className={`w-full flex items-center gap-3 px-4 py-2.5 text-sm text-left
                    ${desactivado ? 'text-slate-300 cursor-not-allowed'
                      : path === actual ? 'text-brand-blue bg-blue-50' : 'text-slate-700 hover:bg-slate-50'}`}
                >
                  <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>
                    {label}
                    {desactivado && <span className="block text-xs">Requiere conexión</span>}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

export default function AccesosEncabezado({ rutas, actual, ancha = true, enLinea = true, onIr }) {
  const alertas = rutas.find(r => r.path === ALERTAS)
  const otras = rutas.filter(r => r.path !== ALERTAS)
  if (!rutas.length) return null
  return (
    <nav aria-label="Accesos rápidos" className="flex items-center gap-1">
      {otras.length > 0 && (ancha
        ? otras.map(r => (
            <BotonAcceso key={r.path} ruta={r} activa={r.path === actual} desactivado={!enLinea && !r.sinConexion} onIr={onIr} />
          ))
        : <MenuMas rutas={otras} actual={actual} enLinea={enLinea} onIr={onIr} />)}
      {alertas && <CampanaAlertas activa={actual === ALERTAS} onIr={() => onIr(ALERTAS)} />}
    </nav>
  )
}
