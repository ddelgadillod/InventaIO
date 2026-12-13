# INV-37 · Historial de conversaciones · Requerimientos

| Campo | Valor |
| --- | --- |
| Jira | INV-37 «Historial de conversaciones» · 5 puntos de historia · Sprint 9 · fecha límite 19-dic |
| Épica | INV-57, chat y aplicación instalable |
| Depende de | INV-36 (la regla de no registrar el texto del chat), INV-39 (Mi cuenta) e INV-69 (copias de producción) |
| Rama | `feature/INV-37-historial`, desde `develop` (`a916b10`) |

Revisión del 12 de diciembre de 2026 contra `develop`. Las decisiones del usuario salen del formulario de ese día; las
marcadas como «propuesta» son técnicas y quedan a su aprobación junto con este documento.

## Términos

| Término | Qué significa aquí |
| --- | --- |
| Conversación | Las preguntas de un usuario a Vera y sus respuestas, desde «Nueva conversación» hasta la siguiente |
| Mensaje guardado | Una pregunta o una respuesta. La respuesta guarda su texto, sus bloques de datos (tablas, tarjetas y gráficas) y si fue de respaldo |
| Consentimiento | La autorización del usuario para guardar sus conversaciones (Ley 1581 de 2012, artículo 9): previa, expresa e informada, y revocable |
| Aviso de privacidad | El texto que explica qué se guarda, para qué, por cuánto tiempo, quién es el responsable y cómo se ejercen los derechos |

## 1. Historia de Jira

Como usuario, quiero que mis conversaciones con Vera se guarden, para revisarlas después.

| Criterio | Tipo | Texto |
| --- | --- | --- |
| 1 | Obligatorio | Las conversaciones se guardan por usuario, solo con su consentimiento |
| 2 | Obligatorio | Lista de conversaciones anteriores, de las que solo ve las suyas |
| 3 | Obligatorio | Iniciar una conversación nueva y borrar una anterior |
| 4 | Obligatorio | Lo que pasa del plazo de retención se borra solo |

Fuera de alcance: búsqueda dentro del historial, compartir conversaciones y usar el historial para entrenar.

## 2. Hallazgos al contrastar con lo construido

| Hallazgo (12-dic) | Consecuencia |
| --- | --- |
| **Hoy no se guarda nada en el servidor.** La web lleva la conversación en la memoria de la página (hasta 40 mensajes) y la pierde al recargar. «Nueva conversación» ya existe y solo vacía la lista | El historial es nuevo de punta a punta; «nueva conversación» sigue siendo de la web |
| **El agente no tiene estado.** En cada pregunta la web le manda el historial reciente (hasta 6 turnos); el Core API lo valida y lo reenvía | Retomar una conversación es cargar sus mensajes en la web y seguir mandando el historial como hoy. El agente no cambia |
| **El Core API ya lee cada evento que reenvía** (`chat/sse.py`): los tokens, los bloques de datos y el final, para su registro sin texto | El mismo Core API puede armar la respuesta completa y guardarla al terminar el flujo, sin depender de lo que mande la web |
| **El registro del chat no lleva el texto** (INV-36, Ley 1581) | Se mantiene. El texto solo va a las tablas del historial, con consentimiento, y nunca a los registros |
| **La copia semanal a S3 incluye el esquema de la aplicación**, y el bucket no tiene regla de vencimiento. Las copias automáticas de la base de producción duran 7 días | Sin una regla, una conversación borrada seguiría para siempre en las copias semanales |
| **Faltan los datos del responsable** para el aviso: son los mismos que están pendientes en el consentimiento de las pruebas con usuarios (INV-38) | El responsable es el usuario (decisión del 12-dic). Sus datos no van al repositorio, que es público: el aviso los lee de la configuración de cada ambiente |
| **«Mi cuenta» (INV-39)** ya agrupa las preferencias del usuario en secciones | El consentimiento se puede cambiar ahí |

## 3. Decisiones

| Decisión | Qué se decidió | Origen |
| --- | --- | --- |
| **Consentimiento** | Opcional. La primera vez que el usuario abre Vera aparece el aviso de privacidad con «Guardar mis conversaciones» o «No guardar». Se cambia después en Mi cuenta. Cada decisión queda registrada con la fecha y la versión del aviso. Sin aceptar, no se guarda nada | Usuario, 12-dic |
| **Retención** | 90 días por mensaje: cada pregunta y cada respuesta se borran solas a los 90 días, y una conversación sin mensajes desaparece | Usuario, 12-dic |
| **Qué se guarda** | La pregunta y, de la respuesta, el texto, los bloques de datos y la marca de respaldo: al retomarla se ve como cuando se respondió | Usuario, 12-dic |
| **Copias** | Las copias semanales de producción en S3 vencen a los 90 días, con una regla de ciclo de vida en OpenTofu que aplica el usuario. El aviso lo dice, junto con las copias automáticas de la base (7 días) | Usuario, 12-dic |
| **Quién ve qué** | Solo el dueño ve sus conversaciones; el gerente no ve las de otros. Pedir una ajena responde 404, igual que una que no existe | Ficha |
| **Quién guarda** | El Core API, al terminar el flujo con éxito, con lo que el agente envió. La web no manda lo que se guarda | Propuesta |
| **Identificador** | Cada conversación tiene un UUID. El Core API lo devuelve en el encabezado `X-Conversacion-Id` y la web lo manda en las preguntas siguientes | Propuesta |
| **Dejar de guardar** | Al pasar de «Guardar» a «No guardar» se borran las conversaciones guardadas, y el aviso lo advierte antes de confirmar. Es la revocación del artículo 9 | Propuesta |
| **El borrado por plazo** | Una tarea dentro del Core API, al arrancar y cada 24 horas. Funciona igual en local, staging y producción, que se enciende cada día, sin temporizadores ni trabajos nuevos | Propuesta |
| **Título de la conversación** | La primera pregunta, recortada a 80 caracteres | Propuesta |
| **Datos del responsable** | El responsable del tratamiento es el usuario: su nombre y su correo institucional, que es también el canal para ejercer los derechos. Viven en la configuración de cada ambiente (`RESPONSABLE_NOMBRE` y `RESPONSABLE_CORREO`: el `.env` en local y Parameter Store en AWS), nunca en el repositorio público. El Core API los entrega con el aviso; si faltan, el aviso muestra «pendiente» | Usuario, 12-dic |

## 4. Diseño

### 4.1 Base de datos (`database/init.sql`, idempotente)

- `app.consentimientos`: `id`, `id_usuario`, `tipo` (`historial_chat`), `aceptado`, `version_aviso` y `registrado_en`. Solo
  se agregan filas: la vigente es la última del usuario, y las anteriores son la prueba de cada decisión.
- `app.conversaciones`: `id` (UUID), `id_usuario`, `titulo`, `creada_en` y `actualizada_en`, con un índice por usuario y
  fecha.
- `app.mensajes_chat`: `id`, `id_conversacion` (se borra con su conversación), `rol` (`usuario` o `agente`), `texto`,
  `bloques` (JSON, solo en las respuestas), `respaldo` y `creado_en`, con un índice por fecha para el borrado por plazo.

### 4.2 Core API

| Ruta | Qué hace |
| --- | --- |
| `GET /api/chat/consentimiento` | La decisión vigente del usuario (`aceptado`, `version_aviso`, `registrado_en`), o vacía si nunca decidió, y el aviso vigente: su versión y el nombre y el correo del responsable |
| `PUT /api/chat/consentimiento` | Registra una decisión. Pasar a «No guardar» borra sus conversaciones |
| `GET /api/chat/conversaciones` | Sus conversaciones, de la más reciente a la más antigua: id, título, fechas y número de mensajes |
| `GET /api/chat/conversaciones/{id}` | Los mensajes de una conversación suya; 404 si no es suya o no existe |
| `DELETE /api/chat/conversaciones/{id}` | Borra una conversación suya; 404 si no es suya o no existe |
| `DELETE /api/chat/conversaciones` | Borra todas las suyas |
| `POST /api/chat/message` (existente) | Acepta un `conversacion_id` opcional. Con el consentimiento vigente, al terminar con éxito guarda la pregunta y la respuesta y devuelve el id en `X-Conversacion-Id`. Sin consentimiento no guarda ni devuelve id |

- Si el flujo termina con error, se cancela o se corta, no se guarda nada de ese turno.
- Una `conversacion_id` que no es del usuario se trata como inexistente: empieza una conversación nueva.
- El registro `inventaio.chat` sigue sin texto; suma solo si el turno se guardó.
- El borrado por plazo corre al arrancar y cada 24 horas: borra los mensajes de más de 90 días y las conversaciones que
  quedan vacías, y deja una línea con cuántos borró.

### 4.3 Web

- **Aviso de privacidad:** al abrir Vera (panel o página) sin decisión registrada. Explica qué se guarda, para qué, por
  cuánto tiempo (90 días, las copias semanales hasta 90 días y las automáticas 7), quién es el responsable y cómo se
  ejercen los derechos (borrar en el historial o dejar de guardar en Mi cuenta). Botones «Guardar mis conversaciones» y
  «No guardar». La pregunta se puede hacer igual mientras decide.
- **Historial:** un botón en el encabezado de Vera abre la lista por fecha, con «Nueva conversación», abrir una para
  retomarla y «Borrar» con confirmación. Sin consentimiento, el botón explica cómo activarlo.
- **Mi cuenta:** la sección «Historial de Vera» con el estado, el aviso y el cambio. Al pasar a «No guardar», confirma
  que se borrará lo guardado.

## 5. Cambios de infraestructura (los aplica el usuario con OpenTofu)

| Recurso | Cambio |
| --- | --- |
| Regla de ciclo de vida del bucket de la bodega (`infra/produccion/`) | Vencen a los 90 días los objetos con el prefijo `volcados/produccion-semanal-`. No toca `produccion-inicial`, ni `predicciones/`, ni los volcados de staging |

El bucket no lo crea OpenTofu: si ya tiene reglas de ciclo de vida, el apply las reemplaza. Antes de aplicar, revisar con
`aws s3api get-bucket-lifecycle-configuration --bucket <bucket>`.

El responsable del aviso llega a la aplicación por `scripts/desplegar.sh`: lee `/inventaio/<ambiente>/responsable-nombre` y
`/inventaio/<ambiente>/responsable-correo` de Parameter Store (tipo String) y los agrega al ConfigMap `inventaio-config`
como `RESPONSABLE_NOMBRE` y `RESPONSABLE_CORREO`. Los crea el usuario en CloudShell (guía de producción, sección 2).

## 6. Criterios de aceptación

| Criterio | Cómo se cumple |
| --- | --- |
| 1, guardar por usuario con consentimiento | El guardado del Core API al terminar el flujo, solo con el consentimiento vigente (sección 4.2) |
| 2, lista solo con las suyas | `GET /api/chat/conversaciones` filtra por el usuario del token; las ajenas dan 404 |
| 3, nueva y borrar | «Nueva conversación» en la web y `DELETE` de una o de todas |
| 4, borrado por plazo | La tarea diaria del Core API, con 90 días por mensaje, y la regla de las copias semanales |

## 7. Casos de prueba

| Caso | Entrada | Resultado esperado | Tipo |
| --- | --- | --- | --- |
| Sin consentimiento | Chatear sin decisión o con «No guardar» | Nada guardado y sin `X-Conversacion-Id` | Integración |
| Con consentimiento | Dos preguntas seguidas | Una conversación con 4 mensajes; la respuesta con texto y bloques | Integración |
| Flujo fallido | El agente responde con error o se cancela | Ese turno no se guarda | Unitaria |
| Aislamiento | El usuario A pide, borra o continúa una conversación de B | 404 al pedir y borrar; continuar empieza una nueva | Unitaria |
| Gerente | El gerente pide la lista | Solo ve las suyas | Unitaria |
| Retención | Un mensaje de hace 91 días y otro de hace 89 | El primero se borra; la conversación sigue con el segundo | Unitaria |
| Conversación vacía | Todos sus mensajes pasan del plazo | La conversación desaparece | Unitaria |
| Revocación | Pasar de «Guardar» a «No guardar» | Se registra la decisión y se borran sus conversaciones | Integración |
| Sin texto en los registros | Una pregunta con una cadena testigo | La cadena no aparece en los registros capturados | Unitaria |
| Aviso | Primera vez en Vera | El aviso aparece una sola vez y la decisión queda registrada | Componente |
| Interfaz | Abrir el historial y retomar una conversación | Se ven los mensajes anteriores, con sus tablas, y la siguiente pregunta lleva su historial | Playwright |

## 8. Plan

| Paso | Contenido | Cuándo |
| --- | --- | --- |
| 1 | Este documento; tablas, rutas del Core API, guardado al terminar el flujo y el borrado por plazo, con sus pruebas | 14 y 15-dic |
| 2 | Web: aviso, historial, retomar y Mi cuenta, con pruebas de componente y Playwright en el stack local | 16 y 17-dic |
| 3 | La regla de las copias en OpenTofu, staging con los tres roles, y el cierre: casillas, comentario y decisiones en «Modelos y decisiones técnicas · parte 2» | 18 y 19-dic |

Cada paso va en su PR hacia `develop`. Producción sigue la decisión del 12-dic: sale con el próximo lote de
funcionalidades.

## 9. Riesgos

| Riesgo | Mitigación |
| --- | --- |
| Guardar respuestas con cifras del negocio aumenta lo que hay que proteger | El consentimiento, los 90 días, las copias que vencen y que cada usuario ve solo lo suyo |
| Datos del responsable sin configurar en un ambiente | El aviso muestra «pendiente»; la guía de producción pide los dos parámetros antes del primer despliegue con INV-37 |
| Una conversación larga pierde sus primeros mensajes a los 90 días | Es lo decidido; el título se conserva mientras quede algún mensaje |
| El borrado por plazo no corre si el Core API no arranca en días | Producción y staging se encienden cada día hábil; el borrado también filtra al leer, así que nunca se muestra un mensaje vencido |
