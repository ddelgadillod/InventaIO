import { renderHook, act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import ChatProvider from './ChatProvider'
import BotonChat from './BotonChat'
import PanelChat from './PanelChat'
import useChatPanel from '../../hooks/useChatPanel'
import useChat from '../../hooks/useChat'
import { renderConUsuario, simularApi, textoSSE, USUARIOS } from '../../test/utils'
import { FLUJO_ALERTAS } from '../../test/vera'

// INV-37: el historial de conversaciones con Vera en la web: el aviso de privacidad, la lista, retomar y borrar
const RUTA = 'POST /api/chat/message'
const CONSENTIMIENTO = 'GET /api/chat/consentimiento'
const AVISO = { version: '2026-12-12', retencion_dias: 90,
  responsable: { nombre: 'Responsable de prueba', correo: 'responsable@ejemplo.co' } }
const decision = aceptado => ({ aceptado, version_aviso: '2026-12-12', registrado_en: '2026-12-12T20:00:00Z' })
const SIN_DECISION = { decision: null, aviso: AVISO }
const GUARDA = { decision: decision(true), aviso: AVISO }
const NO_GUARDA = { decision: decision(false), aviso: AVISO }
const BLOQUE = FLUJO_ALERTAS.find(e => e[0] === 'data')[1]
const GUARDADA = {
  id: 'c1', titulo: '¿Cuántas alertas críticas hay en GLORIETA?', creada_en: '2026-12-12T20:00:00Z',
  actualizada_en: '2026-12-12T20:05:00Z',
  mensajes: [
    { rol: 'usuario', texto: '¿Cuántas alertas críticas hay en GLORIETA?', bloques: [], respaldo: false, creado_en: '2026-12-12T20:00:00Z' },
    { rol: 'agente', texto: 'En GLORIETA hay **243** alertas críticas.', bloques: [BLOQUE], respaldo: false, creado_en: '2026-12-12T20:00:00Z' },
  ],
}
const LISTA = { items: [{ id: 'c1', titulo: GUARDADA.titulo, creada_en: GUARDADA.creada_en,
  actualizada_en: GUARDADA.actualizada_en, mensajes: 2 }] }

function Columna() {
  const { abierto } = useChatPanel()
  return <>{abierto && <PanelChat />}<BotonChat /></>
}

async function abrirVera(usuario = USUARIOS.adminNorte) {
  renderConUsuario(<ChatProvider><Columna /></ChatProvider>, usuario)
  await userEvent.click(screen.getByRole('button', { name: 'Abrir el chat con Vera' }))
}

const preguntadas = api => api.llamadas.filter(l => l.ruta === '/api/chat/message')

describe('useChat con el historial (INV-37)', () => {
  it('guarda el id que devuelve el Core API, lo manda en la siguiente y lo olvida con «Nueva conversación»', async () => {
    const api = simularApi({ [RUTA]: { sse: textoSSE(FLUJO_ALERTAS), headers: { 'X-Conversacion-Id': 'c7' } } })
    const { result } = renderHook(() => useChat())
    act(() => { result.current.enviar('una') })
    await waitFor(() => expect(result.current.fase).toBe('reposo'))
    expect(result.current.conversacionId).toBe('c7')
    expect(preguntadas(api)[0].body.conversacion_id).toBeUndefined()
    act(() => { result.current.enviar('dos') })
    await waitFor(() => expect(result.current.fase).toBe('reposo'))
    expect(preguntadas(api)[1].body.conversacion_id).toBe('c7')
    act(() => { result.current.nuevaConversacion() })
    expect(result.current.conversacionId).toBeNull()
  })

  it('sin el encabezado (no guarda) no hay id; retomar carga los mensajes y continúa esa conversación', async () => {
    const api = simularApi({ [RUTA]: { sse: textoSSE(FLUJO_ALERTAS) } })
    const { result } = renderHook(() => useChat())
    act(() => { result.current.retomar(GUARDADA) })
    expect(result.current.conversacionId).toBe('c1')
    const [usuario, vera] = result.current.mensajes
    expect(usuario).toMatchObject({ rol: 'usuario', texto: GUARDADA.mensajes[0].texto })
    expect(vera).toMatchObject({ rol: 'agente', terminado: true, datos: [BLOQUE], texto: GUARDADA.mensajes[1].texto })
    act(() => { result.current.enviar('¿Y en LA 21?') })
    await waitFor(() => expect(result.current.fase).toBe('reposo'))
    const enviada = preguntadas(api)[0].body
    expect(enviada.conversacion_id).toBe('c1')
    expect(enviada.mensajes.map(m => m.rol)).toEqual(['usuario', 'agente', 'usuario'])
    expect(result.current.conversacionId).toBe('c1')        // sin encabezado nuevo, sigue la misma
    act(() => { result.current.olvidarConversacion('otra') })
    expect(result.current.conversacionId).toBe('c1')
    act(() => { result.current.olvidarConversacion('c1') })
    expect(result.current.conversacionId).toBeNull()
  })
})

describe('Panel de Vera con el historial (INV-37)', () => {
  it('sin decisión muestra el aviso con el responsable; «Guardar» lo registra y el aviso se va', async () => {
    let actual = SIN_DECISION
    const api = simularApi({
      [CONSENTIMIENTO]: () => ({ body: actual }),
      'PUT /api/chat/consentimiento': ({ body }) => { actual = { decision: decision(body.aceptado), aviso: AVISO }; return { body: actual } },
    })
    await abrirVera()
    const aviso = await screen.findByRole('region', { name: 'Aviso de privacidad del historial' })
    expect(aviso).toHaveTextContent('Solo tú las ves: nadie más, tampoco el gerente.')
    expect(aviso).toHaveTextContent('Cada mensaje se borra solo a los 90 días')
    expect(within(aviso).getByRole('link', { name: 'responsable@ejemplo.co' })).toHaveAttribute('href', 'mailto:responsable@ejemplo.co')
    expect(aviso).toHaveTextContent('Responsable del tratamiento: Responsable de prueba')
    await userEvent.click(within(aviso).getByRole('button', { name: 'Guardar mis conversaciones' }))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Aviso de privacidad del historial' })).not.toBeInTheDocument())
    expect(api.llamadas.find(l => l.metodo === 'PUT').body).toEqual({ aceptado: true })
    expect(await screen.findByText(/Se guarda en tu historial/)).toBeInTheDocument()
  })

  it('sin responsable configurado el aviso dice «pendiente»; si la decisión falla, lo explica', async () => {
    simularApi({
      [CONSENTIMIENTO]: { body: { decision: null, aviso: { ...AVISO, responsable: { nombre: null, correo: null } } } },
      'PUT /api/chat/consentimiento': { status: 503, body: { detail: 'Base no disponible' } },
    })
    await abrirVera()
    const aviso = await screen.findByRole('region', { name: 'Aviso de privacidad del historial' })
    expect(aviso).toHaveTextContent('Responsable del tratamiento: pendiente.')
    await userEvent.click(within(aviso).getByRole('button', { name: 'No guardar' }))
    expect(await within(aviso).findByRole('alert')).toHaveTextContent('No se pudo guardar tu decisión')
  })

  it('si no guarda, el historial explica dónde activarlo y el pie no promete guardar', async () => {
    simularApi({ [CONSENTIMIENTO]: { body: NO_GUARDA } })
    await abrirVera()
    await userEvent.click(await screen.findByRole('button', { name: 'Historial de conversaciones' }))
    expect(screen.getByText('Tus conversaciones no se guardan')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Mi cuenta' })).toHaveAttribute('href', '/cuenta')
    expect(screen.queryByText(/Se guarda en tu historial/)).not.toBeInTheDocument()
  })

  it('sin la consulta del consentimiento, el chat sigue y no ofrece el historial', async () => {
    simularApi({ [CONSENTIMIENTO]: { status: 503, body: { detail: 'Base no disponible' } } })
    await abrirVera()
    expect(await screen.findByText(/la asistente de InventAI\/o/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Historial de conversaciones' })).not.toBeInTheDocument()
  })

  it('abre una conversación guardada con sus tablas y la siguiente pregunta la continúa', async () => {
    const api = simularApi({
      [CONSENTIMIENTO]: { body: GUARDA },
      'GET /api/chat/conversaciones': { body: LISTA },
      'GET /api/chat/conversaciones/c1': { body: GUARDADA },
      [RUTA]: { sse: textoSSE(FLUJO_ALERTAS), headers: { 'X-Conversacion-Id': 'c1' } },
    })
    await abrirVera()
    await userEvent.click(await screen.findByRole('button', { name: 'Historial de conversaciones' }))
    const lista = await screen.findByRole('list', { name: 'Conversaciones guardadas' })
    expect(within(lista).getByText(/2 mensajes/)).toBeInTheDocument()
    await userEvent.click(within(lista).getByRole('button', { name: GUARDADA.titulo }))
    const log = screen.getByRole('log', { name: 'Conversación con Vera' })
    expect(await within(log).findByText(GUARDADA.titulo)).toBeInTheDocument()
    expect(within(log).getByRole('table')).toBeInTheDocument()
    await userEvent.type(screen.getByRole('textbox', { name: 'Escribe tu pregunta a Vera' }), '¿Y en LA 21?{Enter}')
    await waitFor(() => expect(preguntadas(api)).toHaveLength(1))
    expect(preguntadas(api)[0].body.conversacion_id).toBe('c1')
  })

  it('borra una conversación con confirmación; si estaba abierta, la siguiente pregunta empieza otra', async () => {
    let items = LISTA.items
    const api = simularApi({
      [CONSENTIMIENTO]: { body: GUARDA },
      'GET /api/chat/conversaciones': () => ({ body: { items } }),
      'GET /api/chat/conversaciones/c1': { body: GUARDADA },
      'DELETE /api/chat/conversaciones/c1': () => { items = []; return { status: 204 } },
      [RUTA]: { sse: textoSSE(FLUJO_ALERTAS) },
    })
    await abrirVera()
    const historial = await screen.findByRole('button', { name: 'Historial de conversaciones' })
    await userEvent.click(historial)
    await userEvent.click(within(await screen.findByRole('list', { name: 'Conversaciones guardadas' }))
      .getByRole('button', { name: GUARDADA.titulo }))
    await userEvent.click(historial)
    const lista = await screen.findByRole('list', { name: 'Conversaciones guardadas' })
    expect(within(lista).getByText(/abierta/)).toBeInTheDocument()
    await userEvent.click(within(lista).getByRole('button', { name: `Borrar «${GUARDADA.titulo}»` }))
    await userEvent.click(within(screen.getByRole('group', { name: 'Confirmar el borrado' })).getByRole('button', { name: 'Borrar' }))
    expect(await screen.findByText(/Todavía no hay conversaciones guardadas/)).toBeInTheDocument()
    expect(api.llamadas.some(l => l.metodo === 'DELETE' && l.ruta === '/api/chat/conversaciones/c1')).toBe(true)
    await userEvent.click(historial)
    await userEvent.type(screen.getByRole('textbox', { name: 'Escribe tu pregunta a Vera' }), 'otra{Enter}')
    await waitFor(() => expect(preguntadas(api)).toHaveLength(1))
    expect(preguntadas(api)[0].body.conversacion_id).toBeUndefined()
  })

  it('una conversación que ya no existe se avisa y la lista se recarga', async () => {
    let items = LISTA.items
    simularApi({
      [CONSENTIMIENTO]: { body: GUARDA },
      'GET /api/chat/conversaciones': () => ({ body: { items } }),
      'GET /api/chat/conversaciones/c1': () => { items = []; return { status: 404, body: { detail: 'La conversación no existe' } } },
    })
    await abrirVera()
    await userEvent.click(await screen.findByRole('button', { name: 'Historial de conversaciones' }))
    await userEvent.click(within(await screen.findByRole('list', { name: 'Conversaciones guardadas' }))
      .getByRole('button', { name: GUARDADA.titulo }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Esa conversación ya no existe.')
    expect(await screen.findByText(/Todavía no hay conversaciones guardadas/)).toBeInTheDocument()
  })
})
