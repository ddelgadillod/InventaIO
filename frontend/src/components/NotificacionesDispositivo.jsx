/**
 * InventAI/o — «Notificaciones en este dispositivo», en Mi cuenta (INV-71, docs/INV-71-requerimientos.md).
 *
 * Activar pide el permiso del navegador, suscribe este dispositivo con la clave pública del Core API y guarda la
 * suscripción; desactivar la borra. Cada dispositivo se activa por separado. Al abrir, si el navegador ya tiene una
 * suscripción con la clave vigente, se vuelve a guardar (por si el servidor la había quitado); con otra clave (la
 * clave cambió), se descarta y queda como no activada.
 */
import { useCallback, useEffect, useState } from 'react'
import { Bell, BellOff } from 'lucide-react'
import { bajaPush, getClavePush, getDispositivosPush, suscribirPush } from '../api/client'
import MensajeError from './MensajeError'
import { fmtConteo } from '../utils/formato'
import { claveABytes, esIosSinInstalar, soportaPush, suscripcionActual } from '../utils/push'

const TEXTOS = {
  ios: 'En iPhone y iPad, las notificaciones llegan solo con la aplicación instalada: en Safari, toca Compartir y '
    + '«Agregar a inicio», abre InventAI/o desde ahí y actívalas en Mi cuenta.',
  'sin-soporte': 'Este navegador no puede recibir notificaciones.',
  'sin-servicio': 'Las notificaciones no están disponibles en este momento.',
  bloqueadas: 'Las notificaciones están bloqueadas para InventAI/o en este navegador. Para recibirlas, permítelas en '
    + 'la configuración del sitio y vuelve a esta página.',
}

const FALLO_NAVEGADOR = { message: 'El navegador no pudo activar las notificaciones. Intenta de nuevo.' }

function queRecibe(rol) {
  return rol === 'gerente'
    ? 'De lunes a sábado a la 1:15 p. m., el resumen de las alertas críticas de todas las ubicaciones.'
    : 'Los recordatorios del gerente, al momento, y de lunes a sábado a la 1:15 p. m., el resumen de tus alertas críticas.'
}

function mismaClave(suscripcion, clave) {
  const actual = suscripcion.options?.applicationServerKey
  if (!actual) return true                                   // el navegador no la informa: se da por buena
  const a = new Uint8Array(actual)
  return a.length === clave.length && a.every((b, i) => b === clave[i])
}

export default function NotificacionesDispositivo({ rol, enLinea }) {
  const [estado, setEstado] = useState('cargando')
  const [dispositivos, setDispositivos] = useState(null)
  const [trabajando, setTrabajando] = useState(false)
  const [error, setError] = useState(null)
  const [aviso, setAviso] = useState(null)
  const [intento, setIntento] = useState(0)

  const revisar = useCallback(async () => {
    if (esIosSinInstalar()) return { estado: 'ios' }
    if (!soportaPush()) return { estado: 'sin-soporte' }
    if (Notification.permission === 'denied') return { estado: 'bloqueadas' }
    let clave
    try {
      clave = claveABytes((await getClavePush()).clave_publica)
    } catch (err) {
      return err.status === 503 ? { estado: 'sin-servicio' } : { estado: 'error', error: err }
    }
    const suscripcion = await suscripcionActual()
    if (suscripcion && Notification.permission === 'granted' && mismaClave(suscripcion, clave)) {
      const r = await suscribirPush(suscripcion.toJSON())
      return { estado: 'activas', dispositivos: r.dispositivos }
    }
    if (suscripcion) await suscripcion.unsubscribe().catch(() => {})
    return { estado: 'inactivas', dispositivos: (await getDispositivosPush()).dispositivos }
  }, [])

  useEffect(() => {
    let vigente = true
    revisar()
      .then(r => { if (vigente) { setEstado(r.estado); setDispositivos(r.dispositivos ?? null); setError(r.error ?? null) } })
      .catch(err => { if (vigente) { setEstado('error'); setError(err) } })
    return () => { vigente = false }
  }, [revisar, intento])

  const activar = async () => {
    setTrabajando(true)
    setError(null)
    setAviso(null)
    let suscripcion = null
    try {
      const permiso = await Notification.requestPermission()
      if (permiso !== 'granted') {
        if (permiso === 'denied') setEstado('bloqueadas')
        else setAviso('No se activaron: el navegador no dio el permiso.')
        return
      }
      const clave = claveABytes((await getClavePush()).clave_publica)
      const registro = await navigator.serviceWorker.ready
      try {
        suscripcion = await registro.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: clave })
      } catch {
        setError(FALLO_NAVEGADOR)
        return
      }
      const r = await suscribirPush(suscripcion.toJSON())
      setEstado('activas')
      setDispositivos(r.dispositivos)
      setAviso('Listo: este dispositivo recibirá las notificaciones.')
    } catch (err) {
      // El servidor no la guardó: sin borrarla del navegador, la página la mostraría activa
      if (suscripcion) await suscripcion.unsubscribe().catch(() => {})
      setError(err)
    } finally {
      setTrabajando(false)
    }
  }

  const desactivar = async () => {
    setTrabajando(true)
    setError(null)
    setAviso(null)
    try {
      const suscripcion = await suscripcionActual()
      if (suscripcion) {
        await bajaPush(suscripcion.endpoint)
        await suscripcion.unsubscribe().catch(() => {})
      }
      const r = await getDispositivosPush()
      setEstado('inactivas')
      setDispositivos(r.dispositivos)
      setAviso('Este dispositivo ya no recibirá notificaciones.')
    } catch (err) {
      setError(err)
    } finally {
      setTrabajando(false)
    }
  }

  if (estado === 'cargando') return <div className="h-16 rounded-lg bg-slate-100 animate-pulse" aria-hidden="true" />

  return (
    <div className="space-y-3">
      {TEXTOS[estado] ? (
        <p className="text-sm text-slate-700">{TEXTOS[estado]}</p>
      ) : estado !== 'error' && (
        <>
          <p className="text-sm text-slate-700">
            {estado === 'activas' ? 'Este dispositivo recibe notificaciones.' : 'Este dispositivo no recibe notificaciones.'}
          </p>
          <p className="text-sm text-slate-600">{queRecibe(rol)}</p>
          {estado === 'activas' ? (
            <button type="button" onClick={desactivar} disabled={trabajando || !enLinea}
              className="inline-flex items-center gap-2 h-9 px-4 rounded-lg border border-slate-200 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
              <BellOff className="w-4 h-4" aria-hidden="true" /> Desactivar en este dispositivo
            </button>
          ) : (
            <button type="button" onClick={activar} disabled={trabajando || !enLinea}
              className="inline-flex items-center gap-2 h-9 px-4 rounded-lg bg-brand-blue text-white text-sm font-semibold disabled:opacity-50">
              <Bell className="w-4 h-4" aria-hidden="true" /> Activar en este dispositivo
            </button>
          )}
          {dispositivos > 0 && (
            <p className="text-xs text-slate-500">
              Tienes las notificaciones activas en {fmtConteo(dispositivos, 'dispositivo', 'dispositivos')}.
            </p>
          )}
        </>
      )}
      {!enLinea && ['activas', 'inactivas'].includes(estado) && (
        <p className="text-xs text-slate-500">Para cambiarlo se necesita conexión.</p>
      )}
      <MensajeError error={error}
        onReintentar={estado === 'error' ? () => { setEstado('cargando'); setIntento(i => i + 1) } : undefined} />
      {aviso && <p role="status" className="text-sm text-green-700">{aviso}</p>}
    </div>
  )
}
