# INV-71 · Notificaciones push de alertas y recordatorios · Requerimientos

| Campo | Valor |
| --- | --- |
| Jira | INV-71 «Recordatorios push de alertas» · 5 puntos de historia · Sprint 9 · fecha límite 22-dic |
| Depende de | INV-70 (aplicación instalable y su service worker) e INV-39 (los recordatorios del gerente como notificaciones dentro de la aplicación) |
| Rama | `feature/INV-71-push`, desde `develop` (`cc4d0f2`) |

Revisión del 12 de diciembre de 2026 contra `develop`. Las decisiones del usuario salen del formulario de ese día; las
marcadas como «propuesta» son técnicas y quedan a su aprobación junto con este documento.

## 1. Historia de Jira

Como gerente o administrador, quiero recibir en el celular un recordatorio con el número de alertas de mi alcance, para
atender lo crítico sin abrir la aplicación.

| Criterio | Tipo | Texto |
| --- | --- | --- |
| 1 | Obligatorio | Suscripción y baja de las notificaciones desde la aplicación (Web Push, con las claves VAPID fuera del repositorio) |
| 2 | Obligatorio | Un comando programado calcula las alertas del alcance de cada usuario y envía el recordatorio en días hábiles |
| 3 | Obligatorio | La notificación no lleva datos de productos: solo el conteo y el enlace |

## 2. Hallazgos al contrastar con lo construido

| Hallazgo (12-dic) | Consecuencia |
| --- | --- |
| **Producción solo está encendida de lunes a sábado de 13:00 a 21:00** (decisión 83) | El resumen de las 7:00 no es posible: va al encender, a las 13:15 |
| **Los recordatorios del gerente ya existen** (INV-39, decisión 86): `POST /api/admin/recordatorios` crea una notificación por destinatario | El push de un recordatorio se engancha ahí, al crearlo |
| **El service worker no atiende el evento push.** `frontend/src/sw.js` solo escucha mensajes de la aplicación (el comentario del Planning decía lo contrario) | Hay que agregar la notificación y el toque que abre la aplicación |
| **El Core API no tiene salida a internet.** Las reglas de red del clúster solo dejan salir a Caddy y al agente; Caddy sale al 443 con los rangos privados y los metadatos de la máquina excluidos | Se le abre lo mismo al Core API, solo el 443, como decisión de seguridad registrada |
| **El resumen de alertas por alcance ya existe** (`GET /api/alertas/resumen`, con los permisos de cada rol) | El conteo de cada usuario sale del mismo cálculo |
| **No hay biblioteca de push** en el Core API | El envío se arma con `http-ece` (el cifrado) y lo que ya está: `httpx` y `PyJWT` (la firma VAPID). `pywebpush` se descartó al programar (12-dic): trae `requests` y `aiohttp`, que el Core API no usa. Dependencias nuevas: `http-ece` y `cryptography` (con `cffi` y `pycparser`), revisadas por pip-audit |
| **El contenido de un push va cifrado de punta a punta** (RFC 8291): los servicios de Google, Mozilla y Apple no pueden leerlo, pero se ve en la pantalla del celular | Se acepta el conteo y el texto del gerente, sin nombres de productos |
| **En iPhone, Web Push solo funciona con la aplicación instalada** (iOS 16.4 o posterior); en Android funciona en Chrome | La verificación en un celular real la hace el usuario con la aplicación instalada |

## 3. Decisiones

| Decisión | Qué se decidió | Origen |
| --- | --- | --- |
| **Qué se envía** | Cada recordatorio del gerente, al instante, a cada destinatario suscrito; y una vez al día, de lunes a sábado a las 13:15, el resumen de las alertas del alcance de cada usuario suscrito | Usuario, 12-dic |
| **Texto** | El resumen con el conteo: «Tienes 12 alertas críticas en LA 21» (el gerente: «en todas las ubicaciones»; bodega: «en la Bodega Central»), sin nombres de productos. El recordatorio con el título y el mensaje que escribió el gerente | Usuario, 12-dic |
| **Quién envía** | El Core API, con salida a internet solo por el 443 (los rangos privados y los metadatos excluidos), como decisión de seguridad registrada. Las claves VAPID en Parameter Store | Usuario, 12-dic |
| **Cuándo se envía el resumen** | Solo si el usuario tiene alertas críticas; sin críticas, no se molesta | Propuesta |
| **Quién dispara el resumen** | Un temporizador de la máquina de producción, lunes a sábado a las 13:15, que corre `python -m push.resumen` dentro del pod del Core API (un proceso liviano: el conteo ya está en caché). En staging se corre a mano para verificar | Propuesta |
| **Dónde se activa** | En Mi cuenta, «Notificaciones en este dispositivo»: activar pide el permiso del navegador y guarda la suscripción; desactivar la borra. Cada dispositivo se suscribe por separado | Propuesta |
| **Tocar la notificación** | Abre la aplicación en Alertas (resumen) o en la página que indica el recordatorio | Propuesta |
| **Suscripciones vencidas** | Si el servicio de push responde 404 o 410, la suscripción se borra | Ficha |
| **El mensaje largo** | El cuerpo de un recordatorio se recorta a 180 caracteres en la notificación; completo, en la aplicación | Propuesta |

## 4. Diseño

### 4.1 Base de datos

`app.suscripciones_push`: `id`, `id_usuario`, `endpoint` (único), `p256dh`, `auth`, `creada_en` y `ultimo_envio`. Una por
dispositivo; un usuario puede tener varias.

### 4.2 Core API

| Ruta o pieza | Qué hace |
| --- | --- |
| `GET /api/push/clave` | La clave pública VAPID, para suscribirse |
| `POST /api/push/suscripciones` | Guarda la suscripción del dispositivo (la misma dirección actualiza la existente) |
| `DELETE /api/push/suscripciones` | Borra la de este dispositivo (por su dirección) |
| `GET /api/push/suscripciones` | Cuántos dispositivos tiene suscritos el usuario |
| Recordatorios (`POST /api/admin/recordatorios`) | Después de crear las notificaciones, envía el push a los destinatarios suscritos, en segundo plano: el gerente no espera |
| `python -m push.resumen` | El resumen del día: el conteo de alertas críticas del alcance de cada usuario suscrito, con el mismo cálculo de `/api/alertas/resumen`. Envía solo si hay críticas |
| `push/envio.py` | Cifra el contenido para cada navegador (RFC 8291), lo firma con la clave VAPID (RFC 8292) y lo envía con un tiempo máximo; solo a los servicios de push de Google, Mozilla, Apple y Microsoft. Borra las suscripciones vencidas (404 o 410) y registra los conteos, sin el texto |

Sin las claves VAPID configuradas, las rutas de suscripción responden 503 y no se envía nada: el resto funciona igual.

### 4.3 Web

- **Mi cuenta:** la sección «Notificaciones en este dispositivo», con el estado (activas, bloqueadas por el navegador o no
  disponibles) y el interruptor. En iPhone sin la aplicación instalada, explica que hay que instalarla.
- **Service worker** (`frontend/src/sw.js`): el evento `push` muestra la notificación, con el ícono de la aplicación; el
  toque abre la aplicación en la página del enlace (o la enfoca si ya está abierta). El resumen reemplaza al del día
  anterior; los recordatorios se acumulan. Un enlace que no sea de la aplicación abre el inicio.
- **Cerrar sesión** (agregado al programar, 12-dic): borra la suscripción de ese dispositivo, en el servidor y en el
  navegador, como INV-70 borra lo guardado. Así, en un equipo compartido, quien entra después no recibe las
  notificaciones de quien salió. Al volver a entrar, se activan otra vez en Mi cuenta.

### 4.4 Infraestructura

- **Reglas de red** (`k8s/base/red.yaml`): el Core API puede salir a internet solo por el 443, sin los rangos privados ni
  los metadatos de la máquina. Va en staging y en producción.
- **Clave VAPID:** `desplegar.sh` genera la privada la primera vez (con openssl) y la guarda cifrada en Parameter Store
  (`vapid-privada`), como los demás secretos, y la pasa al Secret del Core API. La pública se deriva de ella en el Core
  API: no hace falta guardarla. El contacto de la firma es `url-publica`. En local, en `.env` (`python -m push.claves`).
- **Temporizador del resumen** (`inventaio-push-resumen.{service,timer}`, que corre `scripts/push_resumen.sh`): lunes a
  sábado a las 13:15, solo en producción; lo instala `preparar_k3s.sh`. En staging se corre a mano.

## 5. Criterios de aceptación

| Criterio | Cómo se cumple |
| --- | --- |
| 1, suscripción y baja | Mi cuenta y las rutas de suscripción; las claves VAPID en Parameter Store |
| 2, comando programado en días hábiles | `push.resumen` con el temporizador de lunes a sábado a las 13:15 (los días que producción enciende) |
| 3, sin datos de productos | El resumen solo lleva el conteo y la ubicación; el recordatorio, el texto del gerente, que no nombra productos por su cuenta |

## 6. Casos de prueba

| Caso | Entrada | Resultado esperado | Tipo |
| --- | --- | --- | --- |
| Alcance | Administrador de sucursal suscrito | El conteo es solo de su sucursal | Unitaria |
| Sin críticas | Usuario sin alertas críticas | No se envía | Unitaria |
| Suscripción vencida | El servicio de push responde 410 | Se borra la suscripción | Unitaria |
| Recordatorio | El gerente envía a una sucursal | Push a cada destinatario suscrito, con su título y mensaje | Unitaria |
| Sin claves | Sin VAPID configurado | Suscribirse responde 503; el recordatorio se crea igual | Unitaria |
| Salida a internet | Pod del Core API en k3d | Llega al 443 de afuera; no a los metadatos de la máquina | CI (k3d) |
| Celular real | Android o iPhone con la aplicación instalada, en staging | Llegan el recordatorio y el resumen, y el toque abre la página | Manual (usuario) |

## 7. Plan

| Paso | Contenido | Cuándo |
| --- | --- | --- |
| 1 | Este documento; tabla, rutas, envío, recordatorios y resumen, con sus pruebas | 14 y 15-dic |
| 2 | Web: Mi cuenta y el service worker; reglas de red, claves VAPID y temporizador | 16 y 17-dic |
| 3 | Staging con un celular real (el usuario) y el cierre | 18 a 22-dic |

Cada paso va en su PR hacia `develop`. Producción sale con el próximo lote (decisión 96).

## 8. Riesgos

| Riesgo | Mitigación |
| --- | --- |
| Abrir internet al Core API amplía lo que puede alcanzar si lo comprometen | Solo el 443, sin rangos privados ni metadatos; decisión de seguridad registrada; los envíos se registran sin texto |
| El texto del gerente puede llevar datos del negocio a la pantalla del celular | Va cifrado en el camino; se recorta a 180 caracteres; el gerente decide qué escribe |
| Sin un celular real no se puede cerrar | La prueba en el celular la hace el usuario en staging, con la aplicación instalada |
| Un envío lento demora el recordatorio | El envío va en segundo plano y con tiempo máximo; el recordatorio dentro de la aplicación no depende de él |
