/**
 * InventAI/o — Formato de números y fechas (INV-26 fix, A2.11)
 * Una sola implementación para todas las páginas: separador de miles y
 * decimales de es-CO; fechas ISO de la API sin pasar por la zona horaria.
 */

const ENTERO = new Intl.NumberFormat('es-CO', { maximumFractionDigits: 0 })
const CON_DECIMALES = [0, 1, 2, 3].map(d => new Intl.NumberFormat('es-CO', { minimumFractionDigits: d, maximumFractionDigits: d }))
const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']

// 4608 → "4.608"
export function fmtNumero(n) {
  return n === null || n === undefined ? '—' : ENTERO.format(n)
}

// 5.3 → "5,3"; con otros decimales, el α del pronóstico: fmtDecimal(0.893, 3) → "0,893"
export function fmtDecimal(n, decimales = 1) {
  return n === null || n === undefined ? '—' : CON_DECIMALES[decimales].format(n)
}

// Conteo con el sustantivo en singular o plural: "1 producto", "4.046 productos"
export function fmtConteo(n, singular, plural) {
  return `${fmtNumero(n)} ${n === 1 ? singular : plural}`
}

// Cantidad de stock o de ventas según la `unidad` del producto: un decimal en
// los que se venden por kilo ("77,1"), enteros en los demás ("556"). Una
// cantidad distinta de 0 no se redondea a 0: -0,01 kg se ve "-0,01", no "-0,0"
// (la misma regla que texto_cantidad en el Core API)
export function fmtCantidad(n, unidad) {
  if (n === null || n === undefined) return '—'
  let decimales = unidad === 'kg' ? 1 : 0
  while (decimales < 3 && n !== 0 && Number(n.toFixed(decimales)) === 0) decimales += 1
  return CON_DECIMALES[decimales].format(n)
}

// La cantidad con su unidad, como texto_cantidad del Core API y de ml_service:
// "3.366 unidades", "1 unidad", "135,7 kg"
export function fmtCantidadConUnidad(n, unidad) {
  const numero = fmtCantidad(n, unidad)
  if (n === null || n === undefined) return numero
  if (unidad === 'kg') return `${numero} kg`
  return `${numero} ${['1', '-1'].includes(numero) ? 'unidad' : 'unidades'}`
}

// Moneda corta, la misma que usaba el Dashboard de Release 1: $737.9M, $57K, $850
export function fmtMonedaCorta(n) {
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `$${(n / 1_000).toFixed(0)}K`
  return `$${n.toFixed(0)}`
}

// "2025-12-31" → "31 dic 2025"
export function fmtFecha(iso) {
  if (!iso) return '—'
  const [anio, mes, dia] = iso.slice(0, 10).split('-')
  return `${Number(dia)} ${MESES[Number(mes) - 1]} ${anio}`
}

// Un instante (fecha HTTP o ISO) en hora de Colombia: "3 dic 2026, 16:20" (INV-70, lo guardado sin conexión)
export function fmtFechaHora(valor) {
  const fecha = valor ? new Date(valor) : null
  if (!fecha || Number.isNaN(fecha.getTime())) return null
  const partes = Object.fromEntries(new Intl.DateTimeFormat('es-CO', {
    timeZone: 'America/Bogota', year: 'numeric', month: 'numeric', day: 'numeric',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(fecha).map(p => [p.type, p.value]))
  return `${Number(partes.day)} ${MESES[Number(partes.month) - 1]} ${partes.year}, ${partes.hour}:${partes.minute}`
}

// Período de los reportes según la agrupación: "2025-12-31" → "31 dic",
// "2025-W49" → "Sem 49 2025", "2025-12" → "dic 2025"
export function fmtPeriodo(periodo) {
  const semana = /^(\d{4})-W(\d{2})$/.exec(periodo)
  if (semana) return `Sem ${Number(semana[2])} ${semana[1]}`
  const mes = /^(\d{4})-(\d{2})$/.exec(periodo)
  if (mes) return `${MESES[Number(mes[2]) - 1]} ${mes[1]}`
  return fmtFecha(periodo).replace(/ \d{4}$/, '')
}

// INV-39 (H1): la insignia de la campana cabe en dos cifras; el número exacto va en el resumen y en el nombre accesible
export function textoInsignia(total) {
  if (!total) return null
  return total > 99 ? '99+' : String(total)
}

// INV-39 (H2): las iniciales del menú de usuario («Carlos Martínez» → «CM»)
export function iniciales(nombre) {
  return nombre?.split(' ').filter(Boolean).map(n => n[0]).join('').slice(0, 2).toUpperCase() || '??'
}
