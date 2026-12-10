import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import useConexion, { informarRespuesta } from './useConexion'
import { simularConexion } from '../test/utils'

const GUARDADO = 'Wed, 03 Dec 2026 21:20:00 GMT'

describe('useConexion (INV-70)', () => {
  it('sigue los eventos de conexión del navegador', () => {
    const { result } = renderHook(() => useConexion())
    expect(result.current).toEqual({ enLinea: true, guardadoEl: null })
    act(() => simularConexion(false))
    expect(result.current.enLinea).toBe(false)
    act(() => simularConexion(true))
    expect(result.current.enLinea).toBe(true)
  })

  it('recuerda si la última respuesta salió de lo guardado, y lo olvida con una de la red', () => {
    const { result } = renderHook(() => useConexion())
    act(() => informarRespuesta(GUARDADO))
    expect(result.current.guardadoEl).toBe(GUARDADO)
    const antes = result.current
    act(() => informarRespuesta(GUARDADO))
    expect(result.current).toBe(antes)
    act(() => informarRespuesta(undefined))
    expect(result.current.guardadoEl).toBeNull()
  })
})
