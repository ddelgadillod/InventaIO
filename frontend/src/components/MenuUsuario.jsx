/**
 * InventAI/o — Menú de usuario del encabezado (INV-39, H2)
 * Las iniciales arriba a la derecha abren la cuenta: el nombre y el rol, «Mi cuenta» y «Cerrar sesión». Reemplaza el
 * bloque del pie del menú lateral, que con los accesos del encabezado (H1 y H3) queda solo con la navegación.
 */
import { useEffect, useRef, useState } from 'react'
import { LogOut, UserRound, Users } from 'lucide-react'
import { ROLES_NOMBRE } from '../utils/etiquetas'
import { iniciales } from '../utils/formato'

export default function MenuUsuario({ user, version, onMiCuenta, onUsuarios, onSalir }) {
  const [abierto, setAbierto] = useState(false)
  const caja = useRef(null)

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

  const elegir = accion => () => { setAbierto(false); accion() }

  return (
    <div ref={caja} className="relative">
      <button
        type="button"
        onClick={() => setAbierto(a => !a)}
        aria-label={`Cuenta de ${user?.nombre ?? 'usuario'}`}
        aria-haspopup="true"
        aria-expanded={abierto}
        className="w-8 h-8 rounded-full bg-brand-blue text-white text-xs font-bold flex items-center justify-center hover:ring-2 hover:ring-blue-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue focus-visible:ring-offset-2"
      >
        {iniciales(user?.nombre)}
      </button>
      {abierto && (
        <div className="absolute right-0 top-full mt-2 w-64 z-50 bg-white rounded-xl shadow-lg border border-slate-200 py-2">
          <div className="px-4 py-2 border-b border-slate-100">
            <p className="text-sm font-semibold text-slate-800 truncate">{user?.nombre}</p>
            <p className="text-xs text-slate-500 truncate">{user?.email}</p>
            <p className="text-xs text-slate-500">
              {ROLES_NOMBRE[user?.rol] ?? user?.rol}{user?.sucursal_nombre && user?.rol === 'admin_sucursal' ? ` · ${user.sucursal_nombre}` : ''}
            </p>
            {/* En el celular la versión no cabe en el encabezado: va aquí (INV-68, U2) */}
            {version && <p className="sm:hidden mt-1 text-xs text-slate-400">{version}</p>}
          </div>
          <button type="button" onClick={elegir(onMiCuenta)}
            className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-left text-slate-700 hover:bg-slate-50">
            <UserRound className="w-4 h-4" aria-hidden="true" /> Mi cuenta
          </button>
          {/* INV-39 (H4a): el panel de usuarios es solo del gerente */}
          {user?.rol === 'gerente' && onUsuarios && (
            <button type="button" onClick={elegir(onUsuarios)}
              className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-left text-slate-700 hover:bg-slate-50">
              <Users className="w-4 h-4" aria-hidden="true" /> Usuarios
            </button>
          )}
          <button type="button" onClick={elegir(onSalir)}
            className="w-full flex items-center gap-3 px-4 py-2.5 text-sm text-left text-slate-700 hover:bg-red-50 hover:text-red-700">
            <LogOut className="w-4 h-4" aria-hidden="true" /> Cerrar sesión
          </button>
        </div>
      )}
    </div>
  )
}
