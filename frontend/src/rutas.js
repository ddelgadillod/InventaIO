/**
 * InventAI/o — Rutas de la app (INV-26 fix, A2.9)
 * Una sola lista alimenta el menú y las rutas. Una vista nueva agrega aquí
 * su entrada con los roles que la ven (ver frontend/README.md).
 */
import { lazy } from 'react'
import { LayoutDashboard, Package, Bell, BarChart3, TrendingUp, ShoppingCart, UserRound, Users } from 'lucide-react'

// Cada vista se descarga al entrar a ella (A11): recharts y las páginas no
// viajan con el login
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Inventario = lazy(() => import('./pages/Inventario'))
const Alertas = lazy(() => import('./pages/Alertas'))
const Reportes = lazy(() => import('./pages/Reportes'))
const Predicciones = lazy(() => import('./pages/Predicciones'))
const Recomendaciones = lazy(() => import('./pages/Recomendaciones'))
const MiCuenta = lazy(() => import('./pages/MiCuenta'))
const Usuarios = lazy(() => import('./pages/Usuarios'))

export const ROLES = ['gerente', 'admin_sucursal', 'admin_bodega']

// admin_bodega ve el Dashboard desde INV-25 (D1) y el fix de INV-26 (H2).
// INV-70: `sinConexion` marca las vistas que funcionan sin red, con lo guardado; las demás quedan desactivadas.
// INV-39 (H1, H3): `encabezado` las saca del menú lateral y las pone arriba a la derecha (AccesosEncabezado)
export const RUTAS = [
  { path: '/dashboard',  label: 'Dashboard',  icon: LayoutDashboard, roles: ROLES, pagina: Dashboard, sinConexion: true },
  { path: '/inventario', label: 'Inventario', icon: Package,         roles: ROLES, pagina: Inventario },
  { path: '/alertas',    label: 'Alertas',    icon: Bell,            roles: ROLES, pagina: Alertas, sinConexion: true, encabezado: true },
  // INV-26 fix (A9, K5): los tres roles, con la regla de permisos de INV-25
  { path: '/reportes',   label: 'Reportes',   icon: BarChart3,       roles: ROLES, pagina: Reportes, encabezado: true },
  // INV-26 (V6): admin_sucursal queda fijo en su sucursal; la Bodega no se pronostica
  { path: '/predicciones', label: 'Predicciones', icon: TrendingUp, roles: ROLES, pagina: Predicciones },
  // INV-27 (V6): admin_sucursal ve solo su sucursal; admin_bodega, como el gerente
  { path: '/recomendaciones', label: 'Recomendaciones', icon: ShoppingCart, roles: ROLES, pagina: Recomendaciones, encabezado: true },
  // INV-39 (H2): se entra desde el menú de usuario, no desde el menú lateral ni los accesos (`oculta`)
  { path: '/cuenta', label: 'Mi cuenta', icon: UserRound, roles: ROLES, pagina: MiCuenta, sinConexion: true, oculta: true },
  // INV-39 (H4a): el panel de usuarios, solo del gerente; se entra desde el menú de usuario
  { path: '/usuarios', label: 'Usuarios', icon: Users, roles: ['gerente'], pagina: Usuarios, oculta: true },
]

export function rutasDelRol(rol, rutas = RUTAS) {
  return rutas.filter(r => r.roles.includes(rol))
}

// INV-39: el menú lateral lleva las vistas sin `encabezado`; el encabezado, las demás
export function rutasDelMenu(rol, rutas = RUTAS) {
  return rutasDelRol(rol, rutas).filter(r => !r.encabezado && !r.oculta)
}

export function rutasDelEncabezado(rol, rutas = RUTAS) {
  return rutasDelRol(rol, rutas).filter(r => r.encabezado)
}

// La página de inicio de un rol es la primera de la lista que puede ver. INV-39 (H2): si la persona eligió otra en
// «Mi cuenta» y su rol la ve, esa
export function inicioDelRol(rol, rutas = RUTAS, preferida = null) {
  const visibles = rutasDelRol(rol, rutas)
  if (preferida && visibles.some(r => r.path === preferida && !r.oculta)) return preferida
  return visibles[0]?.path ?? '/login'
}

// Las páginas que se pueden elegir como inicio: las del rol, sin las ocultas
export function iniciosPosibles(rol, rutas = RUTAS) {
  return rutasDelRol(rol, rutas).filter(r => !r.oculta)
}
