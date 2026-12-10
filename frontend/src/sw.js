/**
 * InventAI/o — Service worker (INV-70, docs/INV-70-requerimientos.md). vite-plugin-pwa lo compila con Workbox
 * (estrategia injectManifest) e inserta en `self.__WB_MANIFEST` la lista de archivos del build.
 *
 *   - La carcasa (HTML, JS, CSS, íconos y la fuente) se precarga: la aplicación abre sin conexión.
 *   - Las rutas de la aplicación responden con index.html, salvo /api.
 *   - Las consultas de la lista blanca (utils/pwa.js) van «red primero»: si la red no responde en 5 s, sale lo
 *     guardado, que dura 7 días y se separa por usuario.
 *   - Todo lo demás del API, incluida Vera, no pasa por aquí: va directo a la red.
 *   - Una versión nueva espera a que la persona pulse «Actualizar» (AvisoActualizacion.jsx).
 */
import { cleanupOutdatedCaches, createHandlerBoundToURL, precacheAndRoute } from 'workbox-precaching'
import { NavigationRoute, registerRoute } from 'workbox-routing'
import { NetworkFirst } from 'workbox-strategies'
import { ExpirationPlugin } from 'workbox-expiration'
import { CacheableResponsePlugin } from 'workbox-cacheable-response'
import {
  CABECERA_GUARDADO, CACHE_DATOS, ESPERA_RED_SEGUNDOS, MENSAJE_BORRAR, VENCE_SEGUNDOS,
  claveConUsuario, esRutaGuardada, usuarioDelToken,
} from './utils/pwa'

// Cuándo se cerró la sesión por última vez: lo que se pidió antes no se guarda al llegar
let borradoEn = 0

self.addEventListener('message', (evento) => {
  if (evento.data?.type === 'SKIP_WAITING') self.skipWaiting()
  if (evento.data?.type === MENSAJE_BORRAR) {
    borradoEn = Date.now()
    evento.waitUntil(caches.delete(CACHE_DATOS))
  }
})

precacheAndRoute(self.__WB_MANIFEST)
cleanupOutdatedCaches()

registerRoute(new NavigationRoute(createHandlerBoundToURL('/index.html'), { denylist: [/^\/api\//] }))

// La clave lleva el usuario del token; sin token la consulta no entra a esta ruta
const porUsuario = {
  cacheKeyWillBeUsed: async ({ request }) =>
    claveConUsuario(request.url, usuarioDelToken(request.headers.get('Authorization'))),
}

// Una consulta que estaba en curso al cerrar la sesión no vuelve a crear lo guardado al llegar
const despuesDelCierre = {
  requestWillFetch: async ({ request, state }) => {
    state.pedidaEn = Date.now()
    return request
  },
  cacheWillUpdate: async ({ response, state }) => (state?.pedidaEn <= borradoEn ? null : response),
}

// Lo que sale de lo guardado lleva la fecha en que llegó del servidor, para el aviso «Sin conexión»
const marcaGuardado = {
  cachedResponseWillBeUsed: async ({ cachedResponse }) => {
    if (!cachedResponse) return cachedResponse
    const cabeceras = new Headers(cachedResponse.headers)
    cabeceras.set(CABECERA_GUARDADO, cachedResponse.headers.get('Date') ?? '')
    return new Response(await cachedResponse.blob(), {
      status: cachedResponse.status, statusText: cachedResponse.statusText, headers: cabeceras,
    })
  },
}

registerRoute(
  ({ request, url }) => request.method === 'GET' && url.origin === self.location.origin
    && esRutaGuardada(url.pathname) && usuarioDelToken(request.headers.get('Authorization')) !== null,
  new NetworkFirst({
    cacheName: CACHE_DATOS,
    networkTimeoutSeconds: ESPERA_RED_SEGUNDOS,
    // La clave no lleva el token: Vary no debe impedir encontrarla después de renovar la sesión
    matchOptions: { ignoreVary: true },
    plugins: [
      porUsuario,
      despuesDelCierre,
      new CacheableResponsePlugin({ statuses: [200] }),
      new ExpirationPlugin({ maxAgeSeconds: VENCE_SEGUNDOS, maxEntries: 300, purgeOnQuotaError: true }),
      marcaGuardado,
    ],
  }),
)
