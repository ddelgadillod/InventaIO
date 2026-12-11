/**
 * InventAI/o — Panel de usuarios del gerente (INV-39, H4a)
 * El gerente crea cuentas, cambia su nombre, correo, rol o sucursal, las desactiva o activa y restablece su clave. La
 * clave aleatoria se muestra una sola vez. Las reglas las hace cumplir el API (/api/admin): aquí se reflejan para no
 * ofrecer lo que se va a rechazar (su propia cuenta no se desactiva ni cambia de rol). No se borran cuentas.
 */
import { useState } from 'react'
import { Check, Copy, KeyRound, Pencil, Power, Send, UserPlus, X } from 'lucide-react'
import { useAuth } from '../api/AuthContext'
import { accionUsuario, crearUsuario, editarUsuario, getAuditoriaUsuarios, listarUsuarios } from '../api/client'
import EstadoConsulta from '../components/EstadoConsulta'
import FormRecordatorio from '../components/FormRecordatorio'
import MensajeError from '../components/MensajeError'
import { useConsulta } from '../hooks/useConsulta'
import { useSucursales } from '../hooks/useSucursales'
import { ROLES_NOMBRE } from '../utils/etiquetas'
import { fmtFechaHora } from '../utils/formato'

const ACCIONES = {
  crear: 'creó', editar: 'editó', desactivar: 'desactivó', activar: 'activó', restablecer_clave: 'restableció la clave de',
}

function ubicacionDe(u) {
  if (u.rol === 'gerente') return 'Todas'
  if (u.rol === 'admin_bodega') return 'Bodega Central'
  return u.sucursal_nombre ?? '—'
}

function Dialogo({ titulo, onCerrar, children }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div role="dialog" aria-label={titulo} className="w-full max-w-md bg-white rounded-xl shadow-xl p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="font-bold text-slate-800">{titulo}</h3>
          <button type="button" onClick={onCerrar} aria-label="Cerrar" className="p-1 rounded-lg hover:bg-slate-100 text-slate-500">
            <X className="w-5 h-5" />
          </button>
        </div>
        {children}
      </div>
    </div>
  )
}

const ETIQUETA = 'block text-xs font-semibold text-slate-600'
const CAMPO = 'mt-1 w-full h-9 px-3 text-sm rounded-lg border border-slate-200 bg-white outline-hidden focus:border-brand-blue'
const BOTON = 'h-9 px-4 rounded-lg text-sm font-semibold disabled:opacity-50'

function FormUsuario({ usuario, esPropio, onGuardado, onCerrar }) {
  const { fisicas } = useSucursales()
  const [datos, setDatos] = useState(() => ({
    nombre: usuario?.nombre ?? '', email: usuario?.email ?? '', rol: usuario?.rol ?? 'admin_sucursal',
    id_sucursal: usuario?.rol === 'admin_sucursal' ? usuario.id_sucursal : null,
  }))
  const [enviando, setEnviando] = useState(false)
  const [error, setError] = useState(null)
  const cambiar = campo => e => setDatos(d => ({ ...d, [campo]: e.target.value }))
  const sucursalValida = datos.rol !== 'admin_sucursal' || datos.id_sucursal

  const enviar = async e => {
    e.preventDefault()
    setError(null)
    setEnviando(true)
    const cuerpo = { nombre: datos.nombre, email: datos.email, rol: datos.rol,
      id_sucursal: datos.rol === 'admin_sucursal' ? Number(datos.id_sucursal) : null }
    try {
      if (usuario) {
        // Solo lo que cambió: el API rechaza cambiar el propio rol
        const cambios = Object.fromEntries(Object.entries(cuerpo).filter(([k, v]) =>
          k === 'id_sucursal' ? (cuerpo.rol === 'admin_sucursal' && v !== usuario.id_sucursal) : v !== usuario[k]))
        if (cuerpo.rol !== usuario.rol) cambios.rol = cuerpo.rol
        if (!Object.keys(cambios).length) { onCerrar(); return }
        onGuardado(await editarUsuario(usuario.id, cambios), null)
      } else {
        const { usuario: nuevo, clave } = await crearUsuario(cuerpo)
        onGuardado(nuevo, clave)
      }
    } catch (err) {
      setError(err)
      setEnviando(false)
    }
  }

  return (
    <Dialogo titulo={usuario ? `Editar a ${usuario.nombre}` : 'Nuevo usuario'} onCerrar={onCerrar}>
      <form onSubmit={enviar} className="space-y-3">
        <div>
          <label htmlFor="usuario-nombre" className={ETIQUETA}>Nombre</label>
          <input id="usuario-nombre" value={datos.nombre} onChange={cambiar('nombre')} required maxLength={100} className={CAMPO} />
        </div>
        <div>
          <label htmlFor="usuario-correo" className={ETIQUETA}>Correo</label>
          <input id="usuario-correo" type="email" value={datos.email} onChange={cambiar('email')} required className={CAMPO} />
        </div>
        <div>
          <label htmlFor="usuario-rol" className={ETIQUETA}>Rol</label>
          <select id="usuario-rol" value={datos.rol} onChange={cambiar('rol')} disabled={esPropio} className={CAMPO}
            aria-describedby={esPropio ? 'usuario-rol-ayuda' : undefined}>
            {Object.entries(ROLES_NOMBRE).map(([rol, nombre]) => <option key={rol} value={rol}>{nombre}</option>)}
          </select>
        </div>
        {esPropio && <p id="usuario-rol-ayuda" className="-mt-2 text-xs text-slate-500">No puedes cambiar tu propio rol.</p>}
        {datos.rol === 'admin_sucursal' ? (
          <div>
            <label htmlFor="usuario-sucursal" className={ETIQUETA}>Sucursal</label>
            <select id="usuario-sucursal" value={datos.id_sucursal ?? ''} onChange={cambiar('id_sucursal')} required className={CAMPO}>
              <option value="" disabled>Elegir sucursal</option>
              {fisicas.map(s => <option key={s.id_sucursal} value={s.id_sucursal}>{s.nombre}</option>)}
            </select>
          </div>
        ) : (
          <p className="text-xs text-slate-500">
            {datos.rol === 'gerente' ? 'El gerente ve todas las ubicaciones.' : 'El administrador de bodega va con la Bodega Central.'}
          </p>
        )}
        <MensajeError error={error} />
        <button type="submit" disabled={enviando || !sucursalValida} className={`w-full ${BOTON} bg-brand-blue text-white`}>
          {enviando ? 'Guardando…' : usuario ? 'Guardar cambios' : 'Crear usuario'}
        </button>
      </form>
    </Dialogo>
  )
}

// La clave aleatoria se ve esta sola vez: el API no la guarda en claro
function ClaveUnaVez({ usuario, clave, onCerrar }) {
  const [copiada, setCopiada] = useState(false)
  const copiar = async () => {
    try {
      await navigator.clipboard.writeText(clave)
      setCopiada(true)
    } catch {
      setCopiada(false)
    }
  }
  return (
    <Dialogo titulo="Clave de acceso" onCerrar={onCerrar}>
      <p className="text-sm text-slate-600">
        Entrégale esta clave a <span className="font-semibold">{usuario.nombre}</span> ({usuario.email}) por un canal privado.
        <span className="block mt-1 font-semibold text-amber-800">No se vuelve a mostrar.</span>
      </p>
      <div className="flex items-center gap-2">
        <code aria-label="Clave" className="flex-1 min-w-0 break-all rounded-lg bg-slate-100 px-3 py-2 text-sm">{clave}</code>
        <button type="button" onClick={copiar} aria-label="Copiar la clave"
          className="p-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50">
          {copiada ? <Check className="w-4 h-4 text-green-700" /> : <Copy className="w-4 h-4" />}
        </button>
      </div>
      {copiada && <p role="status" className="text-xs text-green-700">Copiada.</p>}
      <button type="button" onClick={onCerrar} className={`w-full ${BOTON} bg-brand-blue text-white`}>Ya la guardé</button>
    </Dialogo>
  )
}

function Confirmar({ titulo, texto, accion, onConfirmar, onCerrar }) {
  const [enviando, setEnviando] = useState(false)
  const [error, setError] = useState(null)
  const confirmar = async () => {
    setEnviando(true)
    setError(null)
    try {
      await onConfirmar()
    } catch (err) {
      setError(err)
      setEnviando(false)
    }
  }
  return (
    <Dialogo titulo={titulo} onCerrar={onCerrar}>
      <p className="text-sm text-slate-600">{texto}</p>
      <MensajeError error={error} />
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCerrar} className={`${BOTON} border border-slate-200 text-slate-700`}>Cancelar</button>
        <button type="button" onClick={confirmar} disabled={enviando} className={`${BOTON} bg-brand-blue text-white`}>
          {enviando ? 'Un momento…' : accion}
        </button>
      </div>
    </Dialogo>
  )
}

export default function Usuarios() {
  const { user } = useAuth()
  const lista = useConsulta(op => listarUsuarios(op), [])
  const actividad = useConsulta(op => getAuditoriaUsuarios(10, op), [])
  const [dialogo, setDialogo] = useState(null)   // {tipo: 'form'|'clave'|'confirmar', ...}
  const recargar = () => { lista.recargar(); actividad.recargar() }
  const cerrar = () => setDialogo(null)

  const guardado = (usuario, clave) => {
    recargar()
    setDialogo(clave ? { tipo: 'clave', usuario, clave } : null)
  }

  const pedir = (u, accion) => {
    const textos = {
      desactivar: { titulo: `Desactivar a ${u.nombre}`, boton: 'Desactivar',
        texto: 'No podrá entrar, y su sesión abierta se cierra desde su siguiente acción. Puedes activarla de nuevo cuando quieras.' },
      activar: { titulo: `Activar a ${u.nombre}`, boton: 'Activar', texto: 'Podrá entrar otra vez con su clave.' },
      'restablecer-clave': { titulo: `Restablecer la clave de ${u.nombre}`, boton: 'Restablecer',
        texto: 'Se genera una clave nueva y la anterior deja de servir. Sus sesiones abiertas siguen hasta que venzan; para cortarlas ya, desactiva la cuenta.' },
    }[accion]
    setDialogo({
      tipo: 'confirmar', ...textos,
      onConfirmar: async () => {
        const r = await accionUsuario(u.id, accion)
        recargar()
        setDialogo(accion === 'restablecer-clave' ? { tipo: 'clave', usuario: r.usuario, clave: r.clave } : null)
      },
    })
  }

  return (
    <div className="p-4 md:p-6 max-w-6xl mx-auto space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-slate-800">Usuarios</h2>
          <p className="text-sm text-slate-500">Crea cuentas, cambia su rol o sucursal, desactívalas o restablece su clave</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {/* INV-39 (H4b): recordatorios que llegan como notificaciones */}
          <button type="button" onClick={() => setDialogo({ tipo: 'recordatorio', inicial: { para: 'todos' } })}
            className={`inline-flex items-center gap-2 ${BOTON} border border-slate-200 text-slate-700 hover:bg-slate-50`}>
            <Send className="w-4 h-4" aria-hidden="true" /> Enviar recordatorio
          </button>
          <button type="button" onClick={() => setDialogo({ tipo: 'form', usuario: null })}
            className={`inline-flex items-center gap-2 ${BOTON} bg-brand-blue text-white`}>
            <UserPlus className="w-4 h-4" aria-hidden="true" /> Nuevo usuario
          </button>
        </div>
      </div>

      <EstadoConsulta consulta={lista}>
        {datos => (
          <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold text-slate-500">
                <tr>
                  <th scope="col" className="px-4 py-3">Nombre</th>
                  <th scope="col" className="px-4 py-3">Correo</th>
                  <th scope="col" className="px-4 py-3">Rol</th>
                  <th scope="col" className="px-4 py-3">Ubicación</th>
                  <th scope="col" className="px-4 py-3">Estado</th>
                  <th scope="col" className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.items.map(u => {
                  const propio = u.id === user?.id
                  return (
                    <tr key={u.id} className={u.activo ? '' : 'text-slate-400'}>
                      <td className="px-4 py-3 font-medium">{u.nombre}{propio && <span className="ml-1 text-xs text-slate-400">(tú)</span>}</td>
                      <td className="px-4 py-3 break-all">{u.email}</td>
                      <td className="px-4 py-3">{ROLES_NOMBRE[u.rol] ?? u.rol}</td>
                      <td className="px-4 py-3">{ubicacionDe(u)}</td>
                      <td className="px-4 py-3">
                        <span className={`text-xs font-semibold px-2 py-0.5 rounded-full ${u.activo ? 'bg-green-50 text-green-700' : 'bg-slate-100 text-slate-500'}`}>
                          {u.activo ? 'Activo' : 'Inactivo'}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          <button type="button" aria-label={`Editar a ${u.nombre}`} title="Editar"
                            onClick={() => setDialogo({ tipo: 'form', usuario: u })}
                            className="p-2 rounded-lg text-slate-600 hover:bg-slate-100"><Pencil className="w-4 h-4" /></button>
                          {u.activo && !propio && (
                            <button type="button" aria-label={`Enviar un recordatorio a ${u.nombre}`} title="Enviar un recordatorio"
                              onClick={() => setDialogo({ tipo: 'recordatorio', inicial: { para: 'usuario', id_usuario: String(u.id) } })}
                              className="p-2 rounded-lg text-slate-600 hover:bg-slate-100"><Send className="w-4 h-4" /></button>
                          )}
                          <button type="button" aria-label={`Restablecer la clave de ${u.nombre}`} title="Restablecer la clave"
                            onClick={() => pedir(u, 'restablecer-clave')}
                            className="p-2 rounded-lg text-slate-600 hover:bg-slate-100"><KeyRound className="w-4 h-4" /></button>
                          <button type="button" aria-label={`${u.activo ? 'Desactivar' : 'Activar'} a ${u.nombre}`}
                            title={propio ? 'No puedes desactivar tu propia cuenta' : u.activo ? 'Desactivar' : 'Activar'}
                            disabled={propio} onClick={() => pedir(u, u.activo ? 'desactivar' : 'activar')}
                            className={`p-2 rounded-lg disabled:opacity-30 disabled:cursor-not-allowed ${u.activo ? 'text-red-600 hover:bg-red-50' : 'text-green-700 hover:bg-green-50'}`}>
                            <Power className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </EstadoConsulta>

      <section aria-labelledby="actividad" className="bg-white rounded-xl border border-slate-200 p-5">
        <h3 id="actividad" className="font-bold text-slate-800 mb-3">Actividad reciente</h3>
        {actividad.datos?.items?.length ? (
          <ul className="space-y-1.5 text-sm text-slate-600">
            {actividad.datos.items.map(e => (
              <li key={e.id}>
                <span className="text-xs text-slate-400">{fmtFechaHora(e.ocurrido_en)}</span>{' · '}
                {e.actor} {ACCIONES[e.accion] ?? e.accion} {e.accion === 'restablecer_clave' ? '' : 'a '}{e.usuario}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-slate-500">{actividad.cargando ? 'Cargando…' : 'Todavía no hay cambios.'}</p>
        )}
      </section>

      {dialogo?.tipo === 'form' && (
        <FormUsuario usuario={dialogo.usuario} esPropio={dialogo.usuario?.id === user?.id} onGuardado={guardado} onCerrar={cerrar} />
      )}
      {dialogo?.tipo === 'recordatorio' && <FormRecordatorio inicial={dialogo.inicial} onCerrar={cerrar} />}
      {dialogo?.tipo === 'clave' && <ClaveUnaVez usuario={dialogo.usuario} clave={dialogo.clave} onCerrar={cerrar} />}
      {dialogo?.tipo === 'confirmar' && (
        <Confirmar titulo={dialogo.titulo} texto={dialogo.texto} accion={dialogo.boton} onConfirmar={dialogo.onConfirmar} onCerrar={cerrar} />
      )}
    </div>
  )
}
