import { createContext, useContext, useState, useEffect } from 'react'
import { getProfile, getTokens, clearTokens, logout as apiLogout } from '../api/client'

// Exportado para que las pruebas inyecten el usuario (src/test/utils.jsx)
export const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  // Sin token no hay perfil que cargar: se arranca sin esperar, y el efecto no cambia el estado de inmediato
  const [loading, setLoading] = useState(() => Boolean(getTokens().access))

  useEffect(() => {
    if (!getTokens().access) return
    getProfile()
      .then(setUser)
      // INV-70: sin red (estado 0) la sesión se conserva. Con el perfil guardado por el service worker se entra igual,
      // y si no hay nada guardado se pide entrar cuando vuelva la red. Solo una respuesta del servidor la borra
      .catch(err => { if (err?.status !== 0) clearTokens() })
      .finally(() => setLoading(false))
  }, [])

  // INV-70: al volver la red se valida la sesión con el servidor (un 401 sin renovación posible lleva al login)
  useEffect(() => {
    const alVolver = () => {
      if (!getTokens().access) return
      getProfile()
        .then(setUser)
        .catch(err => {
          if (err?.status === 0) return
          clearTokens()
          setUser(null)
        })
    }
    window.addEventListener('online', alVolver)
    return () => window.removeEventListener('online', alVolver)
  }, [])

  const loginSuccess = (userData) => {
    setUser(userData)
  }

  // INV-39 (H2): «Mi cuenta» cambia el nombre y el encabezado lo muestra enseguida
  const actualizarUsuario = (perfil) => setUser(u => ({ ...u, ...perfil }))
  const logout = async () => {
    await apiLogout()
    setUser(null)
  }

  return (
    <AuthContext.Provider value={{ user, loading, loginSuccess, logout, actualizarUsuario }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be inside AuthProvider')
  return ctx
}
