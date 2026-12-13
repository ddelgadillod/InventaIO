/**
 * InventAI/o — Mi cuenta (INV-39, H2)
 * La persona ve sus datos, cambia su nombre y su contraseña y elige su página de inicio. El correo, el rol y la
 * sucursal los cambia el gerente: aquí solo se ven. El nombre se guarda con PATCH /api/auth/me; la página de inicio,
 * en este navegador (utils/preferencias.js).
 * INV-37: «Historial de Vera», el aviso de privacidad y la decisión de guardar o no las conversaciones.
 * INV-71: «Notificaciones en este dispositivo» (components/NotificacionesDispositivo.jsx).
 */
import { useState } from 'react'
import { KeyRound } from 'lucide-react'
import { useAuth } from '../api/AuthContext'
import { actualizarPerfil, cambiarConsentimientoHistorial, getConsentimientoHistorial } from '../api/client'
import CambiarPassword from '../components/CambiarPassword'
import EstadoConsulta from '../components/EstadoConsulta'
import { TextoAviso } from '../components/chat/AvisoHistorial'
import MensajeError from '../components/MensajeError'
import NotificacionesDispositivo from '../components/NotificacionesDispositivo'
import useConexion from '../hooks/useConexion'
import { useConsulta } from '../hooks/useConsulta'
import { iniciosPosibles, inicioDelRol } from '../rutas'
import { ROLES_NOMBRE } from '../utils/etiquetas'
import { fmtConteo } from '../utils/formato'
import { guardarInicio, leerInicio } from '../utils/preferencias'

function ubicacion(user) {
  if (user?.rol === 'gerente') return 'Todas las ubicaciones'
  if (user?.rol === 'admin_bodega') return 'Bodega Central'
  return user?.sucursal_nombre ?? '—'
}

function Seccion({ titulo, children }) {
  const id = `cuenta-${titulo.toLowerCase().replace(/\s+/g, '-')}`
  return (
    <section aria-labelledby={id} className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
      <h3 id={id} className="font-bold text-slate-800">{titulo}</h3>
      {children}
    </section>
  )
}

// INV-37: guardar o no las conversaciones con Vera. Dejar de guardar borra lo guardado: se confirma antes
function HistorialVera({ enLinea }) {
  const consulta = useConsulta(op => getConsentimientoHistorial(op), [])
  const [confirmando, setConfirmando] = useState(false)
  const [guardando, setGuardando] = useState(false)
  const [error, setError] = useState(null)
  const [aviso, setAviso] = useState(null)

  const decidir = async aceptado => {
    setGuardando(true)
    setError(null)
    setAviso(null)
    try {
      const r = await cambiarConsentimientoHistorial(aceptado)
      setAviso(aceptado
        ? 'Tus conversaciones con Vera se guardarán desde ahora.'
        : `Dejaste de guardar tus conversaciones${r.conversaciones_borradas
          ? `: se ${r.conversaciones_borradas === 1 ? 'borró' : 'borraron'} ${fmtConteo(r.conversaciones_borradas, 'conversación', 'conversaciones')}`
          : ''}.`)
      setConfirmando(false)
      consulta.recargar()
    } catch (err) {
      setError(err)
    } finally {
      setGuardando(false)
    }
  }

  return (
    <Seccion titulo="Historial de Vera">
      <EstadoConsulta consulta={consulta} alto="h-16">
        {({ decision, aviso: textoAviso }) => (
          <div className="space-y-3">
            <p className="text-sm text-slate-700">
              {decision === null
                ? 'Todavía no decidiste si guardar tus conversaciones con Vera.'
                : decision.aceptado ? 'Tus conversaciones con Vera se guardan.' : 'Tus conversaciones con Vera no se guardan.'}
            </p>
            <TextoAviso aviso={textoAviso} />
            {confirmando ? (
              <div role="group" aria-label="Confirmar" className="flex flex-wrap items-center gap-2 text-sm">
                <span className="text-slate-700">Se borrarán todas tus conversaciones guardadas. ¿Dejar de guardar?</span>
                <button type="button" onClick={() => decidir(false)} disabled={guardando || !enLinea}
                  className="h-9 px-4 rounded-lg bg-red-600 text-white text-sm font-semibold disabled:opacity-50">
                  Sí, dejar de guardar
                </button>
                <button type="button" onClick={() => setConfirmando(false)}
                  className="h-9 px-4 rounded-lg border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50">
                  Cancelar
                </button>
              </div>
            ) : decision?.aceptado ? (
              <button type="button" onClick={() => setConfirmando(true)} disabled={!enLinea}
                className="h-9 px-4 rounded-lg border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                Dejar de guardar
              </button>
            ) : (
              <button type="button" onClick={() => decidir(true)} disabled={guardando || !enLinea}
                className="h-9 px-4 rounded-lg bg-brand-blue text-white text-sm font-semibold disabled:opacity-50">
                Guardar mis conversaciones
              </button>
            )}
            <MensajeError error={error} />
            {aviso && <p role="status" className="text-sm text-green-700">{aviso}</p>}
          </div>
        )}
      </EstadoConsulta>
    </Seccion>
  )
}

export default function MiCuenta() {
  const { user, actualizarUsuario } = useAuth()
  const { enLinea } = useConexion()
  const [nombre, setNombre] = useState(user?.nombre ?? '')
  const [guardando, setGuardando] = useState(false)
  const [error, setError] = useState(null)
  const [aviso, setAviso] = useState(null)
  const [cambiandoPassword, setCambiandoPassword] = useState(false)
  const [inicio, setInicio] = useState(() => inicioDelRol(user?.rol, undefined, leerInicio(user?.id)))
  const [avisoInicio, setAvisoInicio] = useState(null)

  const limpio = nombre.trim().replace(/\s+/g, ' ')
  const cambio = limpio && limpio !== user?.nombre

  const guardarNombre = async e => {
    e.preventDefault()
    setError(null)
    setAviso(null)
    setGuardando(true)
    try {
      const perfil = await actualizarPerfil(limpio)
      actualizarUsuario(perfil)
      setNombre(perfil.nombre)
      setAviso('Nombre guardado.')
    } catch (err) {
      setError(err)
    } finally {
      setGuardando(false)
    }
  }

  const elegirInicio = e => {
    const ruta = e.target.value
    setInicio(ruta)
    setAvisoInicio(guardarInicio(user?.id, ruta)
      ? 'Al entrar en este navegador se abrirá esta página.'
      : 'Este navegador no deja guardar la preferencia: se abrirá el inicio de siempre.')
  }

  return (
    <div className="p-4 md:p-6 max-w-3xl mx-auto space-y-5">
      <div>
        <h2 className="text-lg font-bold text-slate-800">Mi cuenta</h2>
        <p className="text-sm text-slate-500">Tus datos, tu contraseña y tus preferencias</p>
      </div>

      <Seccion titulo="Datos">
        <form onSubmit={guardarNombre} className="space-y-2">
          <label htmlFor="cuenta-nombre" className="block text-xs font-semibold text-slate-600">Nombre</label>
          <div className="mt-1 flex gap-2">
            <input id="cuenta-nombre" value={nombre} onChange={e => { setNombre(e.target.value); setAviso(null) }}
              maxLength={100} required autoComplete="name"
              className="flex-1 min-w-0 h-9 px-3 text-sm rounded-lg border border-slate-200 outline-hidden focus:border-brand-blue" />
            <button type="submit" disabled={!cambio || guardando || !enLinea}
              className="h-9 px-4 rounded-lg bg-brand-blue text-white text-sm font-semibold disabled:opacity-50">
              {guardando ? 'Guardando…' : 'Guardar'}
            </button>
          </div>
          {!enLinea && <p className="text-xs text-slate-500">Para guardar el nombre se necesita conexión.</p>}
          <MensajeError error={error} />
          {aviso && <p role="status" className="text-sm text-green-700">{aviso}</p>}
        </form>
        <dl className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-sm">
          <div>
            <dt className="text-xs font-semibold text-slate-600">Correo</dt>
            <dd className="text-slate-800 break-all">{user?.email}</dd>
            <dd className="text-xs text-slate-500">Lo cambia el gerente</dd>
          </div>
          <div>
            <dt className="text-xs font-semibold text-slate-600">Rol</dt>
            <dd className="text-slate-800">{ROLES_NOMBRE[user?.rol] ?? user?.rol}</dd>
          </div>
          <div>
            <dt className="text-xs font-semibold text-slate-600">Ubicación</dt>
            <dd className="text-slate-800">{ubicacion(user)}</dd>
          </div>
        </dl>
      </Seccion>

      <Seccion titulo="Contraseña">
        <p className="text-sm text-slate-600">Usa al menos 8 caracteres. Al cambiarla, la sesión sigue abierta en este equipo.</p>
        <button type="button" onClick={() => setCambiandoPassword(true)} disabled={!enLinea}
          className="inline-flex items-center gap-2 h-9 px-4 rounded-lg border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          <KeyRound className="w-4 h-4" aria-hidden="true" /> Cambiar contraseña
        </button>
      </Seccion>

      <Seccion titulo="Preferencias">
        <div>
          <label htmlFor="cuenta-inicio" className="block text-xs font-semibold text-slate-600">Página de inicio</label>
          <select id="cuenta-inicio" value={inicio} onChange={elegirInicio}
            className="mt-1 block w-full sm:w-72 h-9 px-3 text-sm rounded-lg border border-slate-200 bg-white outline-hidden focus:border-brand-blue">
            {iniciosPosibles(user?.rol).map(r => <option key={r.path} value={r.path}>{r.label}</option>)}
          </select>
        </div>
        {avisoInicio && <p role="status" className="text-sm text-slate-600">{avisoInicio}</p>}
      </Seccion>

      <Seccion titulo="Notificaciones en este dispositivo">
        <NotificacionesDispositivo rol={user?.rol} enLinea={enLinea} />
      </Seccion>

      <HistorialVera enLinea={enLinea} />

      {cambiandoPassword && <CambiarPassword onCerrar={() => setCambiandoPassword(false)} />}
    </div>
  )
}
