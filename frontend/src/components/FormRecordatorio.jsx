/**
 * InventAI/o — Enviar un recordatorio (INV-39, H4b), solo el gerente
 * A una persona, a los usuarios de una ubicación o a todos, con un título, un mensaje y, si se quiere, la página a la
 * que lleva. Se abre desde el panel de usuarios o desde una alerta, con los datos ya puestos.
 */
import { useState } from 'react'
import { X } from 'lucide-react'
import { useAuth } from '../api/AuthContext'
import { enviarRecordatorio, listarUsuarios } from '../api/client'
import { useConsulta } from '../hooks/useConsulta'
import { useSucursales } from '../hooks/useSucursales'
import { BODEGA, ROLES_NOMBRE } from '../utils/etiquetas'
import MensajeError from './MensajeError'

const PAGINAS = { '': 'Ninguna', '/alertas': 'Alertas', '/inventario': 'Inventario', '/recomendaciones': 'Recomendaciones',
  '/predicciones': 'Predicciones', '/reportes': 'Reportes', '/dashboard': 'Dashboard' }
const ETIQUETA = 'block text-xs font-semibold text-slate-600'
const CAMPO = 'mt-1 w-full h-9 px-3 text-sm rounded-lg border border-slate-200 bg-white outline-hidden focus:border-brand-blue'

export default function FormRecordatorio({ inicial = {}, onEnviado, onCerrar }) {
  const { user } = useAuth()
  const { sucursales } = useSucursales()
  const [datos, setDatos] = useState({ para: 'usuario', id_usuario: '', id_sucursal: '', titulo: '', mensaje: '', enlace: '',
    ...Object.fromEntries(Object.entries(inicial).map(([k, v]) => [k, v ?? ''])) })
  const personas = useConsulta(op => listarUsuarios(op), [], { activo: datos.para === 'usuario' })
  const [enviando, setEnviando] = useState(false)
  const [error, setError] = useState(null)
  const [enviados, setEnviados] = useState(null)
  const cambiar = campo => e => setDatos(d => ({ ...d, [campo]: e.target.value }))

  const enviar = async e => {
    e.preventDefault()
    setError(null)
    setEnviando(true)
    const cuerpo = { para: datos.para, titulo: datos.titulo, mensaje: datos.mensaje, enlace: datos.enlace || null }
    if (datos.para === 'usuario') cuerpo.id_usuario = Number(datos.id_usuario)
    if (datos.para === 'sucursal') cuerpo.id_sucursal = Number(datos.id_sucursal)
    try {
      const { enviados: n } = await enviarRecordatorio(cuerpo)
      setEnviados(n)
      onEnviado?.(n)
    } catch (err) {
      setError(err)
    } finally {
      setEnviando(false)
    }
  }

  const activas = (personas.datos?.items ?? []).filter(u => u.activo && u.id !== user?.id)
  // El destino cuenta cuando ya está en su lista: con los datos puestos desde una fila o una alerta, la lista todavía
  // puede estar cargando, y la casilla obligatoria vacía frenaría el envío sin decir nada.
  const destinoListo = datos.para === 'todos' || (datos.para === 'usuario'
    ? activas.some(u => String(u.id) === String(datos.id_usuario))
    : sucursales.some(s => String(s.id_sucursal) === String(datos.id_sucursal)))
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <form role="dialog" aria-label="Enviar recordatorio" onSubmit={enviar}
        className="w-full max-w-md bg-white rounded-xl shadow-xl p-5 space-y-3 max-h-full overflow-y-auto">
        <div className="flex items-center justify-between">
          <h3 className="font-bold text-slate-800">Enviar recordatorio</h3>
          <button type="button" onClick={onCerrar} aria-label="Cerrar" className="p-1 rounded-lg hover:bg-slate-100 text-slate-500">
            <X className="w-5 h-5" />
          </button>
        </div>
        {enviados != null ? (
          <>
            <p role="status" className="text-sm text-green-700">
              Enviado a {enviados} {enviados === 1 ? 'persona' : 'personas'}. Lo verán en sus notificaciones.
            </p>
            <button type="button" onClick={onCerrar} className="w-full h-9 rounded-lg bg-brand-blue text-white text-sm font-semibold">Listo</button>
          </>
        ) : (
          <>
            <div>
              <label htmlFor="recordatorio-para" className={ETIQUETA}>Para</label>
              <select id="recordatorio-para" value={datos.para} onChange={cambiar('para')} className={CAMPO}>
                <option value="usuario">Una persona</option>
                <option value="sucursal">Una ubicación</option>
                <option value="todos">Todos</option>
              </select>
            </div>
            {datos.para === 'usuario' && (
              <div>
                <label htmlFor="recordatorio-persona" className={ETIQUETA}>Persona</label>
                <select id="recordatorio-persona" value={datos.id_usuario} onChange={cambiar('id_usuario')} required className={CAMPO}>
                  <option value="" disabled>{personas.cargando ? 'Cargando personas…' : 'Elegir persona'}</option>
                  {activas.map(u => <option key={u.id} value={u.id}>{u.nombre} · {ROLES_NOMBRE[u.rol] ?? u.rol}</option>)}
                </select>
                {personas.error && <div className="mt-2"><MensajeError error={personas.error} onReintentar={personas.recargar} /></div>}
              </div>
            )}
            {datos.para === 'sucursal' && (
              <div>
                <label htmlFor="recordatorio-ubicacion" className={ETIQUETA}>Ubicación</label>
                <select id="recordatorio-ubicacion" value={datos.id_sucursal} onChange={cambiar('id_sucursal')} required className={CAMPO}>
                  <option value="" disabled>Elegir ubicación</option>
                  {sucursales.map(s => (
                    <option key={s.id_sucursal} value={s.id_sucursal}>{s.tipo === BODEGA ? 'Bodega Central' : s.nombre}</option>
                  ))}
                </select>
              </div>
            )}
            <div>
              <label htmlFor="recordatorio-titulo" className={ETIQUETA}>Título</label>
              <input id="recordatorio-titulo" value={datos.titulo} onChange={cambiar('titulo')} required maxLength={120} className={CAMPO} />
            </div>
            <div>
              <label htmlFor="recordatorio-mensaje" className={ETIQUETA}>Mensaje</label>
              <textarea id="recordatorio-mensaje" value={datos.mensaje} onChange={cambiar('mensaje')} required maxLength={1000} rows={4}
                className="mt-1 w-full px-3 py-2 text-sm rounded-lg border border-slate-200 outline-hidden focus:border-brand-blue" />
            </div>
            <div>
              <label htmlFor="recordatorio-enlace" className={ETIQUETA}>Lleva a la página</label>
              <select id="recordatorio-enlace" value={datos.enlace} onChange={cambiar('enlace')} className={CAMPO}>
                {Object.entries(PAGINAS).map(([ruta, nombre]) => <option key={ruta} value={ruta}>{nombre}</option>)}
              </select>
            </div>
            <MensajeError error={error} />
            <button type="submit" disabled={enviando || !destinoListo || !datos.titulo.trim() || !datos.mensaje.trim()}
              className="w-full h-9 rounded-lg bg-brand-blue text-white text-sm font-semibold disabled:opacity-50">
              {enviando ? 'Enviando…' : 'Enviar'}
            </button>
          </>
        )}
      </form>
    </div>
  )
}
