# INV-70: aplicación instalable (PWA) con Dashboard y Alertas sin conexión

**Estado:** implementada el 3-dic-2026 en `feature/INV-70-pwa`. Se probó en local con un navegador real (17 de 17 comprobaciones). Faltan la corrida en staging y, con INV-69, la de producción.

## 1. Decisiones del usuario (3-dic, dos formularios)

Las tomó el usuario después de ver el panorama de los service workers y de lo que funciona sin conexión.

| Tema | Decisión |
| --- | --- |
| Qué se guarda | Solo lo visitado con conexión: el Dashboard y las Alertas por reglas, por cada sucursal elegida, más el perfil y la lista de sucursales. La pestaña «Con IA» no |
| Vencimiento | 7 días, lo mismo que la renovación de la sesión. Siempre se borra al cerrar sesión |
| Sesión sin conexión | Se entra con el perfil guardado. Al volver la red, se valida |
| Menú sin conexión | Inventario, Reportes, Predicciones y Recomendaciones, desactivados con «Requiere conexión» |
| Instalación | La opción del navegador, sin botón propio |
| Íconos | Fondo azul marino #162d4a |
| Barra del sistema | Azul marino #1e3a5f, como el menú |
| Versión nueva | Aviso «Hay una versión nueva · Actualizar» |

## 2. Lo que se encontró antes de codificar

- **Íconos:** existían, pero `index.html` no enlazaba ninguno y todos tenían fondo transparente. En iPhone eso sale negro, y en Android el hexágono se recortaba en el círculo.
- **Arranque:** si `/api/auth/me` fallaba, la sesión se borraba, también cuando solo faltaba la red. Sin cambiarlo, la aplicación cerraba la sesión al abrirse sin conexión.
- **Despliegue:** S3 y CloudFront ya servían el service worker y el manifiesto tal cual, sin redirigirlos a `index.html` y con `no-cache`. La política de seguridad de contenido (`default-src 'self'`) los permite si el registro va en el bundle, sin script en línea.
- **Fuente:** la fuente DM Sans ya iba dentro de la aplicación desde INV-68, así que entra en la precaché.

## 3. Diseño

### 3.1 Manifiesto e íconos

- **El manifiesto lo genera `vite-plugin-pwa`** (`frontend/vite.config.js`) con estos campos:
  - nombre InventAI/o;
  - `display: standalone`;
  - inicio en `/`, que lleva a la página del rol;
  - idioma es-CO;
  - colores #1e3a5f para la barra y #162d4a para la pantalla de arranque.
- **`scripts/iconos_pwa.py`** genera, desde el logo, los íconos que tienen fondo:
  - el de 192 y el de 512, con el logo al 76 %;
  - el enmascarable de 512, con el logo al 62 % para que quede dentro de la zona segura del 80 %;
  - el de iPhone, de 180;
  - `favicon.ico`.
- **Favicon:** `index.html` enlaza el SVG del logo, el `.ico` de respaldo, el ícono de iPhone y el color de la barra.

### 3.2 Service worker (`frontend/src/sw.js`)

- **Cómo se construye:** Workbox en modo `injectManifest`, porque la caché por usuario y la marca de lo guardado no caben en la configuración automática. El registro va en el bundle (`virtual:pwa-register/react`), con aviso para actualizar.
- **La carcasa:** se precarga el HTML, el JS, el CSS, los íconos y la fuente (45 archivos, unos 880 KB). La navegación responde con `index.html`, salvo `/api`.
- **La lista blanca** (`frontend/src/utils/pwa.js`) va «red primero», con 5 s de espera:
  - el perfil y las sucursales;
  - las 5 consultas del Dashboard;
  - la lista y el resumen de las alertas por reglas;
  - las categorías.
  
  Todo lo demás del API no pasa por el service worker: los otros módulos, «Con IA», el login, la renovación y Vera.
- **Por usuario:** la clave de cada respuesta guardada lleva el `sub` del token de acceso, que viaja en cada consulta. Otra persona en el mismo equipo pide la misma URL con otra clave y nunca la encuentra. El token no se verifica aquí, porque solo separa lo guardado; el que lo valida es el servidor.
- **Vencimiento:** 7 días, con un máximo de 300 respuestas. Solo se guardan respuestas 200.
- **Marca de lo guardado:** lo que sale de lo guardado lleva la cabecera `X-InventAIo-Guardado` con la fecha en que llegó del servidor. Con ella el banner dice cuándo se guardó.
- **Cierre de sesión:**
  - la página borra la caché y le avisa al service worker;
  - el service worker ya no guarda ninguna consulta pedida antes del cierre. Sin eso, una consulta del Dashboard que todavía estaba en curso volvía a crear lo guardado al llegar; lo detectó la prueba en el navegador.

### 3.3 La aplicación

- **`useConexion`:** dice si el navegador tiene red y si la última respuesta salió de lo guardado.
- **Banner ámbar `AvisoConexion`:** muestra «Sin conexión · se muestran los datos guardados el 3 dic 2026, 16:20», o «Conexión lenta» si hay red pero respondió lo guardado.
- **Menú:** sin conexión quedan activos el Dashboard y Alertas (`sinConexion` en `rutas.js`). Los demás, desactivados con «Requiere conexión». Si se llega por la URL, `RequiereConexion` lo explica y lleva al Dashboard.
- **Vera:** sin conexión, el botón flotante queda deshabilitado con «Vera necesita conexión». Si el panel está abierto cuando se cae la red, lo avisa y no deja enviar.
- **Alertas:** sin conexión, la pestaña «Con IA» dice que necesita conexión y no consulta.
- **Sesión (`AuthContext`):**
  - un fallo de red ya no borra la sesión;
  - al volver la red se pide el perfil otra vez;
  - si el servidor la rechaza, se cierra.
- **Versión nueva:** `AvisoActualizacion` muestra el aviso con el botón «Actualizar» y pregunta cada hora si hay una versión nueva.

### 3.4 Despliegue

- **S3:** el manifiesto se sube con su tipo (`application/manifest+json`). `sw.js` va con `no-cache`, como todo lo que está fuera de `assets/`.
- **La imagen web (Nginx):** sirve el manifiesto con su tipo.
- **Infraestructura:** no cambia.

## 4. Pruebas

- **Vitest** (365 pruebas, 28 nuevas; cobertura del frontend del 98 %):
  - reglas de la lista blanca y del usuario del token;
  - borrado al cerrar sesión;
  - estado de conexión, banner y aviso de versión;
  - menú y módulos sin conexión, Vera, la pestaña «Con IA» y la sesión sin red;
  - fecha y hora del banner.
- **Navegador real** (Playwright y Chromium contra el build servido con `vite preview` y el Core API local; 17 de 17):
  - manifiesto e íconos;
  - el service worker controla la página;
  - guarda solo la lista blanca, con el usuario en la clave;
  - sin conexión abre el Dashboard con la sesión, el banner, los datos, el menú y Vera;
  - las Alertas guardadas, «Con IA» y un módulo por URL;
  - otra persona no ve lo del gerente;
  - cerrar sesión deja 0 respuestas guardadas;
  - sin violaciones de la política de contenido.
  
  Las capturas van en la carpeta privada de evidencias, porque muestran cifras del negocio.

## 5. Pendiente

- **Corrida en staging:** la misma prueba del navegador, más la instalación real en Android con el ícono.
- **Corrida en producción** (definición de hecho 3): con INV-69. Una PWA queda atada a su dominio, así que si producción tiene otro, se instala de nuevo allí.
- **iOS:** la instalación es con «Compartir › Agregar a inicio» y la caché tiene límites propios del sistema. Se documentan y no bloquean.
