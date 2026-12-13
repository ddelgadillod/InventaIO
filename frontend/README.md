# Frontend de InventAI/o

React 18, React Router 7, Vite 8 y Tailwind 4, contra el Core API (puerto
8000). Este documento es la guía para trabajar sobre la base que dejó el fix de
INV-26 (`docs/INV-26-fix.md`): las convenciones, cómo agregar una vista y la
matriz de qué endpoint usa cada pantalla. Cada historia que consuma o agregue
un endpoint actualiza la matriz.

## Stack

| Paquete | Versión | Notas |
| --- | --- | --- |
| `react`, `react-dom` | 18.3 | |
| `react-router` | 7 | Se importa de `react-router` (ya no de `react-router-dom`) |
| `vite` | 8 | Empaqueta con Rolldown; `@vitejs/plugin-react` 6 |
| `tailwindcss` | 4 | Con `@tailwindcss/vite`. La configuración está en `src/index.css` (`@theme`): no hay `tailwind.config.js` ni `postcss.config.js` |
| `vitest`, `@vitest/coverage-v8` | 5 | Con jsdom 26 y Testing Library 16. Los `console.log` de las pruebas que pasan no se muestran: `npx vitest run --silent=false` |
| `recharts` | 2 | Solo en Dashboard, Reportes y Predicciones; va en su propio archivo (ver "Cómo agregar una vista") |

`src/index.css` tiene, además del tema, un bloque de compatibilidad con
Tailwind 3: color de borde gris por defecto, cursor de mano en los botones y
placeholder gris. Tailwind 4 usa su paleta en OKLCH: los rojos y verdes de la
librería son algo más vivos que en Tailwind 3; los colores de la marca
(`brand-*`) no cambian.

## Correr y probar

Requiere Node 22.12 o superior (`engines` en `package.json`; `.nvmrc` con 22),
que pide Vitest 5. npm avisa con `EBADENGINE` si la versión no alcanza, y con
Node 18 Vite no arranca (`SyntaxError: Identifier 'addon' has already been
declared`).

El ambiente es Linux, como el servidor y el CI: en Windows, Ubuntu en WSL2 con
el repositorio en `~/InventaIO` (ver `docs/AMBIENTE-DESARROLLO.md`). `apt`
instala Node 18; el 22 se instala con nvm:

```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
source ~/.bashrc
nvm install 22     # en frontend/, `nvm use` toma la versión de .nvmrc
```

**`node_modules` es del sistema donde se instaló.** Vite 8 (Rolldown) y
Tailwind 4 (`lightningcss`, `oxide`) traen binarios nativos: se instala con
`npm ci` en Linux y no se copia desde Windows. Por eso el repositorio no va en
`/mnt/c`: ahí también serían lentos los montajes de Docker y Vite no vería los
cambios. Chrome en Windows abre http://localhost:5173 servido desde WSL sin
configuración extra.

Con el Core API arriba (`docker compose up -d ml-service api`; `--build` solo si
cambió un `requirements.txt` o un `Dockerfile`):

```bash
npm ci
npm run dev        # http://localhost:5173; /api va al 8000 con 130 s de espera
npm run test       # pruebas (Vitest + Testing Library)
npm run test:cov   # con cobertura; falla por debajo del 80 %
npm run build
npm audit          # debe dar 0 vulnerabilidades; el CI falla con altas en producción
```

Usuarios de prueba: `gerente@inventaio.co`, `admin.principal@inventaio.co`,
`admin.norte@inventaio.co`, `admin.sur@inventaio.co` y `bodega@inventaio.co`,
con clave `admin123`. Los crea o los restablece (por ejemplo, después de probar
el cambio de contraseña) el seed del Core API:

```bash
docker exec inventaio-api python -m scripts.seed_usuarios
```

## Servir con Nginx (como en producción)

`frontend/Dockerfile` compila la app con Node 22 y la sirve con Nginx 1.30, en
la variante sin root (`nginxinc/nginx-unprivileged`, usuario 101, puerto 8080),
configurado en `frontend/nginx.conf`. Nginx:
- pasa `/api` al Core API;
- devuelve `index.html` en cualquier otra ruta, para React Router;
- guarda un año los archivos de `assets/`, que llevan un hash en el nombre;
- comprime el JSON.

En local corre como el servicio `web` del compose, con un perfil propio para que
`docker compose up -d ml-service api` no lo arranque. Con el Core API arriba
(`--no-deps` construye y arranca solo `web`, sin recrear el Core API ni
ml_service):

```bash
docker compose --profile web up -d --build --no-deps web   # http://localhost:8080
bash scripts/probar_nginx_timeout.sh              # prueba los tiempos de espera; unos 2 min y medio
```

Los tiempos de espera, de adentro hacia afuera. Cada tramo espera más que el
anterior, así que el error que ve el usuario es el del tramo que de verdad falló:

| Tramo | Espera | Dónde se fija |
| --- | --- | --- |
| ml_service calcula las recomendaciones | 20 a 40 s en frío | — |
| Core API → ml_service | 120 s; después, 504 | `ML_SERVICE_TIMEOUT_SEGUNDOS` (`api/core/config.py`) |
| Cliente → `/api/ml/*` y `/api/alertas/ml` | 130 s | `TIMEOUT_ML_MS` (`src/api/client.js`) |
| Proxy de Vite (desarrollo) | 130 s | `PROXY_TIMEOUT_MS` (`vite.config.js`) |
| Nginx → Core API (producción) | 135 s; sin configurarlo serían 60 s | `proxy_read_timeout` (`nginx.conf`) |

Nginx resuelve el nombre del Core API en cada petición (`resolver 127.0.0.11`,
el DNS de Docker): si el contenedor `api` se reinicia y cambia de IP, no se
queda con la vieja. La imagen no tiene SSL ni dominio, que son de INV-34.
`/api/chat/` va sin buffer ni gzip para el streaming de Vera
(`nginx/chat-sse.conf`, de INV-36); no hay WebSocket.

## Aplicación instalable (INV-70)

La aplicación se instala desde el navegador y muestra el Dashboard y las Alertas por reglas sin conexión, con lo
último que se vio. El diseño y las decisiones están en `docs/INV-70-requerimientos.md`.

- **Archivos:**
  - `src/sw.js`, el service worker;
  - `src/utils/pwa.js`, la lista blanca, la clave por usuario y el borrado;
  - `src/hooks/useConexion.js`;
  - los avisos `AvisoConexion`, `AvisoActualizacion` y `RequiereConexion`;
  - el manifiesto, en `vite.config.js`.
- **Íconos:** `python scripts/iconos_pwa.py`, desde la raíz, los genera con fondo azul marino a partir de `public/logo/logo-512.png`.
- **En desarrollo** (`npm run dev`) no hay service worker. Para probarlo hay que servir el build: `npm run build` y
  `npx vite preview`, con el proxy a `localhost:8000`. En Chrome, el panel Application muestra el manifiesto, el
  service worker y la caché `inventaio-datos-v1`. Con «Offline» en el panel Network se prueba sin conexión.
- **Pruebas:** en jsdom no hay service worker. `src/test/setup.js` simula el registro, y `simularConexion(false)`
  (`src/test/utils.jsx`) cambia `navigator.onLine`.

## Estructura

| Carpeta | Qué hay |
| --- | --- |
| `src/api/` | `client.js` (todas las llamadas al Core API, `ApiError`), `chat.js` (el chat en streaming: lector de SSE y `enviarMensaje`) y `AuthContext.jsx` (sesión) |
| `src/hooks/` | `useConsulta` (consultas desde las páginas), `useSucursal` (ubicación según el rol), `useSucursales` (lista de ubicaciones, una sola carga), `useChat` (la conversación con Vera y su máquina de estados), `useChatPanel` (el contexto del panel), `useMedia` (media queries: menú y ventana de Vera) y `useTitulo` (título de la pestaña) |
| `src/components/chat/` | Vera (INV-35): `ChatProvider` (en `AppShell`), `BotonChat`, `PanelChat` (carga diferida; ventana flotante que se maximiza, pantalla completa en el celular), `MensajeChat`, `TablaDatos`, `Markdown` (sin HTML crudo), `Vera` (ícono y avatar, con las barras «pensando»), `BotonPreguntarVera` («Preguntar a Vera» desde una página; hoy, Alertas, como ícono) y `BotonCopiar` (copiar una respuesta sin Markdown) |
| `src/components/` | Piezas compartidas: `SucursalSelector` (con `incluirBodega` y `opcionVacia`), `Cargando`, `MensajeError`, `EstadoConsulta`, `GuardaRol`, `DistintivoBodega`, `DetalleInventario`, `CambiarPassword` |
| `src/utils/` | `formato.js` (números, conteos en singular o plural, cantidades por unidad, solas o con su unidad, con la misma regla que los textos del Core API, moneda, fechas), `graficas.js` (puntos de los meses aislados, barras de Predicciones), `etiquetas.js` (nombres de alertas, estados, ubicaciones, unidad de venta, riesgo y ramas del modelo, y urgencias, grupos, motivos, tipos y acciones de las recomendaciones; `etiquetaDe` para un valor sin etiqueta), `riesgo.js` (riesgo según el pronóstico), `csv.js` (exportación con el formato de Excel en Colombia), `periodos.js` (atajos de período de Reportes), y los de Vera: `chat.js` (eventos, historial, errores y motivos de no disponible), `markdown.js`, `preguntasRapidas.js` (por rol y por página, validadas contra el agente) y `tablaVera.js` (tablas de Vera a CSV, con las cifras como números) |
| `src/pages/` | Una página por ruta: Dashboard, Inventario, Alertas, Reportes, Predicciones, Recomendaciones y Login |
| `src/rutas.js` | La lista `RUTAS`: alimenta el menú y las rutas; cada página se descarga al entrar a ella |
| `src/test/` | `setup.js`, `utils.jsx` (`renderConUsuario`, `simularApi` con `sse` para flujos, `textoSSE`, `flujoDe`, `USUARIOS`) y `vera.js` (flujos reales del agente) |

## Convenciones

1. **Toda función de `client.js` tiene una pantalla que la usa y sus pruebas.** Una función nueva entra con la vista que la consume.
2. **Ningún dato de la bodega va fijo en el código.** Categorías, ubicaciones y tipos se piden al Core API.
3. **Una sola implementación de cada cosa:**
   - consultas con `useConsulta`; el chat en streaming, con `chat.js` y `useChat` (`useConsulta` no sirve para un flujo);
   - errores con `ApiError` y `MensajeError` (o `EstadoConsulta`);
   - números y fechas con `formato.js`;
   - nombres con `etiquetas.js`;
   - ubicaciones con `useSucursales` y `useSucursal`;
   - menú y rutas con `RUTAS`.
4. **Identificadores.** El pronóstico y el histórico van por `id_producto` e `id_sucursal`; las recomendaciones, por nombre de sucursal (`sucursalNombre` de `useSucursal`).
5. **La Bodega Central.** Se muestra con `nombreUbicacion` ("Bodega Central") y `DistintivoBodega`. No vende: no se le piden ventas.
6. **Todo endpoint aparece en la matriz** con su pantalla o su destino. Una funcionalidad nueva o que haga falta se reporta en la matriz y en su historia antes de implementarse.
7. **Lo nuevo o tocado queda con pruebas**, dentro de la cobertura de `vite.config.js`.

## Cómo agregar una vista

1. **La función en `client.js`**, con el último argumento `op` pasado a `apiFetch`, y su prueba en `client.test.js`. Para ML, `conTimeoutML(op)` (130 s).
2. **La página en `src/pages/`**, con `useConsulta` y `EstadoConsulta`:

   ```jsx
   const { sucursalId, sucursalNombre, showSelector, rawSucursalId, setSucursalId } = useSucursal()
   const compras = useConsulta(
     op => getRecomendacionesCompras({ sucursal: sucursalNombre }, op),   // pasar op a client.js
     [sucursalNombre],
   )
   return (
     <EstadoConsulta consulta={compras} aviso="La primera consulta tarda hasta 40 s">
       {datos => <Tabla lineas={datos.compras} />}
     </EstadoConsulta>
   )
   ```

   `useConsulta(fn, deps, { timeoutMs, activo })`: `fn` recibe `{ signal, timeoutMs }`; con `activo: false` no consulta.
3. **La entrada en `RUTAS`** (`src/rutas.js`) con su `path`, `label`, `icon`, `roles` y `pagina`. El menú y la guarda por rol salen de ahí. La página se declara con `lazy(() => import('./pages/Predicciones'))`, como las demás: así no viaja con el login y el build no pasa de 500 kB por archivo. `App.jsx` muestra `Cargando` mientras se descarga.
4. **Las pruebas de la página**, con `renderConUsuario` y `simularApi`:

   ```jsx
   simularApi({ 'POST /api/ml/predict': { status: 404, body: { detail: 'historia insuficiente' } } })
   renderConUsuario(<Predicciones />, USUARIOS.adminPrincipal)
   expect(await screen.findByRole('alert')).toHaveTextContent('historia insuficiente')
   ```

   Si `App.test.jsx` navega a la página nueva, se importa al inicio del archivo (`import './pages/Predicciones'`), como Dashboard y Alertas: con la suite en paralelo, la primera descarga puede pasar el segundo de espera de `findBy`.
5. **La página en la cobertura** (`test.coverage.include` de `vite.config.js`).
6. **La fila de cada endpoint en la matriz**, abajo.

## Matriz endpoint → pantalla → historia

Los 31 endpoints del Core API al cierre de INV-35: 28 tienen pantalla, los 2
de proveedores no se consumen por decisión (proveedores simulados) y el health
es de infraestructura. Ninguno queda sin destino.

| Endpoint | Función de `client.js` | Pantalla | Dónde |
| --- | --- | --- | --- |
| `POST /api/auth/login` | `login` | Login | Release 1 |
| `POST /api/auth/refresh` | `tryRefresh` (desde `apiFetch` y `enviarMensaje`) | Todas; Vera | Release 1; INV-35 (Y2: el chat la reutiliza) |
| `POST /api/auth/logout` | `logout` | Menú del usuario | Release 1 |
| `GET /api/auth/me` | `getProfile` | Sesión | Fix de INV-26 (A2.6) |
| `PATCH /api/auth/password` | `cambiarPassword` | Menú del usuario | Fix de INV-26 (A3.7) |
| `GET /api/consulta/productos` | `getProductos` | Predicciones (buscador) | INV-26 (busca también por código, V11) |
| `GET /api/consulta/productos/{id}` | `getProducto` | Detalle de inventario | Fix de INV-26 (A3.6) |
| `GET /api/consulta/productos/{id}/ventas` | `getVentasProducto` | Predicciones (8 ventanas del gráfico) | INV-26 |
| `GET /api/consulta/sucursales` | `getSucursales` (vía `useSucursales`) | Selector de todas las páginas | Fix de INV-26 (A2.5) |
| `GET /api/consulta/proveedores` | — | — | No se consume: proveedores simulados |
| `GET /api/consulta/proveedores/{id}` | — | — | No se consume: proveedores simulados |
| `GET /api/consulta/categorias` | `getCategorias` | Inventario; Recomendaciones | Fix de INV-26 (A3.4); INV-27 |
| `GET /api/consulta/inventario` | `getInventario` | Inventario | Fix de INV-26 (A3.4; `unidad` y `semaforo=inconsistencia` en A8) |
| `GET /api/consulta/inventario/detalle` | `getInventarioDetalle` | Detalle de inventario; Predicciones (stock y cobertura) | Fix de INV-26 (A3.6); INV-26 |
| `GET /api/consulta/inventario/resumen` | `getInventarioResumen` | Dashboard | Fix de INV-26 (A3.2; conteo de `inconsistencia` en A8) |
| `GET /api/consulta/inventario/valorizado` | `getValorizado` | Reportes | Fix de INV-26 (A9) |
| `GET /api/alertas` | `getAlertas` | Alertas | Fix de INV-26 (A3.5; páginas de 50 desde la API en A8) |
| `GET /api/alertas/resumen` | `getAlertasResumen` | Dashboard, Alertas | Fix de INV-26 (A3.2, A3.5) |
| `GET /api/alertas/ml` | `getAlertasML` | Alertas (sección "Alertas con IA") | INV-28 (páginas de 50; espera de 130 s como `/api/ml/*`) |
| `GET /api/reportes/kpis` | `getKPIs` | Dashboard | Fix de INV-26 (A3.2; "En riesgo" = bajo + crítico del semáforo en A8, K9) |
| `GET /api/reportes/ventas` | `getVentas` | Reportes | Fix de INV-26 (A9) |
| `GET /api/reportes/ventas/comparativa` | `getComparativa` | Reportes | Fix de INV-26 (A9) |
| `GET /api/reportes/ventas/top-productos` | `getTopProductos` | Dashboard | Fix de INV-26 (A3.2) |
| `GET /api/reportes/tendencias` | `getVentasTendencia` | Dashboard; Reportes | Fix de INV-26 (A3.2; con categoría, agrupación y una serie por sucursal en A9) |
| `GET /api/reportes/distribucion-categorias` | `getDistribucionCategorias` | Reportes | Fix de INV-26 (A9) |
| `GET /api/ml/recomendaciones/compras` | `getRecomendacionesCompras` | Recomendaciones (pestaña Compras) | INV-27 |
| `GET /api/ml/recomendaciones/transferencias` | `getRecomendacionesTransferencias` | Recomendaciones (pestaña Transferencias) | INV-27 |
| `POST /api/ml/predict` | `predecir` | Predicciones | INV-26 |
| `POST /api/chat/message` | `enviarMensaje` (`src/api/chat.js`, SSE) | Vera (panel global, en todas las páginas; «Preguntar a Vera» en Alertas) | INV-35 (contrato v1.1 de `docs/INV-36-api-chat.md`) |
| `GET /api/chat/health` | `saludVera` (`src/api/chat.js`; no usa `apiFetch`, que descarta el `motivo` del 503) | Vera, al abrirse: aviso y envío bloqueado si el agente no está listo | INV-35 (M3 del 27-oct) |
| `GET /api/push/clave` | `getClavePush` | Mi cuenta («Notificaciones en este dispositivo») | INV-71 (503 sin push: «no disponibles») |
| `GET /api/push/suscripciones` | `getDispositivosPush` | Mi cuenta | INV-71 |
| `POST /api/push/suscripciones` | `suscribirPush` | Mi cuenta (activar, y al abrir si ya estaba activa) | INV-71 |
| `DELETE /api/push/suscripciones` | `bajaPush` | Mi cuenta (desactivar); cerrar sesión | INV-71 |
| `GET /api/health` | — | — | Infraestructura, sin pantalla |
