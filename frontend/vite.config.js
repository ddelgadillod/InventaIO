import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { VitePWA } from 'vite-plugin-pwa'
import { readFileSync } from 'node:fs'

// INV-68 (U2): la versión que muestran la barra superior y el login sale de package.json (src/version.js)
const { version } = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8'))

// La primera consulta de recomendaciones tarda hasta 40 s en frío y el Core
// API espera a ml_service hasta 120 s: el proxy no debe cortar antes (G4).
// En producción, Nginx espera 135 s (nginx.conf)
const PROXY_TIMEOUT_MS = 130_000

// INV-70: la aplicación instalable. Decisiones del usuario del 3-dic: ícono con fondo azul marino #162d4a y barra
// del sistema azul marino #1e3a5f, como el menú (docs/INV-70-requerimientos.md)
const MANIFIESTO = {
  id: '/',
  name: 'InventAI/o',
  short_name: 'InventAI/o',
  description: 'Inventario, alertas y pronóstico de la red de sucursales',
  lang: 'es-CO',
  dir: 'ltr',
  start_url: '/',
  scope: '/',
  display: 'standalone',
  theme_color: '#1e3a5f',
  background_color: '#162d4a',
  icons: [
    { src: '/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
    { src: '/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
    { src: '/icon-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
  ],
}

const pwa = VitePWA({
  // src/sw.js propio, con Workbox: la caché por usuario y la marca de lo guardado no caben en generateSW
  strategies: 'injectManifest',
  srcDir: 'src',
  filename: 'sw.js',
  // La versión nueva espera a que la persona pulse «Actualizar» (AvisoActualizacion.jsx). El registro va en el
  // bundle, no como script en línea, por la política de seguridad de contenido
  registerType: 'prompt',
  injectRegister: false,
  manifest: MANIFIESTO,
  // Los íconos ya entran por globPatterns: sin esto quedarían dos veces en la precaché
  includeManifestIcons: false,
  injectManifest: {
    globPatterns: ['**/*.{js,css,html,woff2,svg,png,ico}'],
    globIgnores: ['og-image.png', 'logo/logo-512.png'],
  },
  devOptions: { enabled: false },
})

export default defineConfig({
  plugins: [react(), tailwindcss(), pwa],
  define: { __APP_VERSION__: JSON.stringify(version) },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        timeout: PROXY_TIMEOUT_MS,
        proxyTimeout: PROXY_TIMEOUT_MS,
      },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.js'],
    css: false,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'html'],
      // Cobertura de H5: la base compartida, las páginas adaptadas y las vistas nuevas (V9)
      include: [
        'src/api/**', 'src/hooks/**', 'src/utils/**', 'src/components/**', 'src/rutas.js',
        'src/pages/Dashboard.jsx', 'src/pages/Inventario.jsx', 'src/pages/Alertas.jsx', 'src/pages/Reportes.jsx',
        'src/pages/Login.jsx', 'src/pages/Predicciones.jsx', 'src/pages/Recomendaciones.jsx', 'src/pages/MiCuenta.jsx', 'src/pages/Usuarios.jsx',
      ],
      exclude: ['src/**/*.test.{js,jsx}', 'src/test/**'],
      thresholds: { lines: 80, functions: 80, branches: 80, statements: 80 },
    },
  },
})
