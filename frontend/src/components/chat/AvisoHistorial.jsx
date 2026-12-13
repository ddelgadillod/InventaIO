import { ShieldCheck } from 'lucide-react'
import { fmtFecha } from '../../utils/formato'

/**
 * INV-37: el aviso de privacidad del historial de Vera (Ley 1581 de 2012, artículo 12): qué se guarda, para qué, por
 * cuánto tiempo, quién es el responsable y cómo se ejercen los derechos. Los datos del responsable vienen del Core API
 * (la configuración de cada ambiente); si faltan, dice «pendiente». `TextoAviso` también va en Mi cuenta.
 */
export function TextoAviso({ aviso }) {
  const { nombre, correo } = aviso.responsable ?? {}
  return (
    <div className="space-y-2 text-xs text-slate-600">
      <p>
        Si aceptas, InventAI/o guarda tus preguntas a Vera y sus respuestas, con sus tablas y cifras, para que puedas
        revisarlas y retomarlas después.
      </p>
      <ul className="list-disc pl-4 space-y-1">
        <li>Solo tú las ves: nadie más, tampoco el gerente.</li>
        <li>
          Cada mensaje se borra solo a los {aviso.retencion_dias} días. Las copias de seguridad semanales se borran a
          los 90 días, y las automáticas, a los 7.
        </li>
        <li>
          Puedes borrar una conversación cuando quieras y dejar de guardar en Mi cuenta. Al dejar de guardar se borra
          todo lo guardado.
        </li>
        <li>
          Responsable del tratamiento: {nombre ?? 'pendiente'}
          {correo && <> · <a href={`mailto:${correo}`} className="underline text-brand-blue">{correo}</a></>}. Ahí
          puedes consultar, corregir o pedir que se supriman tus datos.
        </li>
      </ul>
      <p>Si no aceptas, Vera funciona igual y no se guarda nada. Versión del aviso: {fmtFecha(aviso.version)}.</p>
    </div>
  )
}

export default function AvisoHistorial({ aviso, onDecidir, decidiendo, error }) {
  return (
    <section aria-label="Aviso de privacidad del historial" className="rounded-xl border border-brand-blue/30 bg-blue-50/60 p-3 space-y-2">
      <p className="flex items-center gap-1.5 text-sm font-semibold text-brand-navy">
        <ShieldCheck className="w-4 h-4 shrink-0" aria-hidden="true" /> ¿Guardamos tus conversaciones con Vera?
      </p>
      <TextoAviso aviso={aviso} />
      {error && <p role="alert" className="text-xs text-red-700">{error}</p>}
      <div className="flex flex-wrap gap-2 pt-1">
        <button type="button" onClick={() => onDecidir(true)} disabled={decidiendo}
          className="text-xs font-semibold px-3 py-1.5 rounded-lg bg-brand-blue text-white hover:bg-blue-700 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue focus-visible:ring-offset-2">
          Guardar mis conversaciones
        </button>
        <button type="button" onClick={() => onDecidir(false)} disabled={decidiendo}
          className="text-xs font-semibold px-3 py-1.5 rounded-lg bg-white border border-slate-300 text-slate-700 hover:bg-slate-50 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue">
          No guardar
        </button>
      </div>
    </section>
  )
}
