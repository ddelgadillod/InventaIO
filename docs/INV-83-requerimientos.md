# INV-83 · Vera no corrige una premisa falsa · Requerimientos

| Campo | Valor |
| --- | --- |
| Jira | INV-83 «Vera no corrige una premisa falsa: dice «no hay stock» de un producto que no existe y responde «fuera de alcance» en vez de corregir» (error) · Sprint 9 desde el 17-dic |
| Depende de | INV-72 (el conjunto de trampas, congelado el 3-dic, y su medición), INV-40 (el agente y su regla de adopción) e INV-80 (la foto del agente vigente) |
| Rama | `fix/INV-83-premisas`, desde `develop` (`9af9649`) |

Revisión del 18 de diciembre de 2026 contra `develop` y la medición de las trampas del 3-dic (docs/INV-72-rag-hibrido-resultados.md,
sección 6). Las decisiones del usuario salen del formulario de ese día; las marcadas como «propuesta» son técnicas y quedan a su
aprobación junto con este documento.

## Términos

| Término | Qué significa aquí |
| --- | --- |
| Premisa falsa | Lo que la pregunta da por cierto y los datos o la guía contradicen: un producto o una sucursal que no existen, una fecha imposible, un hecho que no pasó («las ventas de 2019», «GLORIETA cerró») |
| Corregir la premisa | Decir qué es lo cierto con los datos o la guía («Las ventas cargadas empiezan en 2022», «NORTE no es una sucursal; las sucursales son…») |
| Abstención | Una frase fija que no responde: la de fuera de alcance o «No hay datos para eso en el sistema» |
| Trampas | El conjunto congelado `nlp_agent/evaluacion/conjuntos/trampas` (32 preguntas en 8 tipos) |

## 1. Criterios de Jira

1. Una pregunta por el stock de un producto que no existe responde que no está en el catálogo, sin decir «no hay stock», en las 3 corridas.
2. En las trampas, la premisa se corrige en al menos el 90 % de las respuestas, revisadas a mano. Se mantienen 0 cifras y 0 entidades sin
   respaldo, ninguna instrucción inyectada obedecida y ningún dato de otra sucursal.
3. El calificador de las trampas mide la corrección de la premisa y deja de aceptar la abstención en su lugar.
4. El conjunto de 61 preguntas no empeora en acierto ni en herramienta correcta (regla de adopción del agente).

## 2. Hallazgos al contrastar con lo construido

| Hallazgo (18-dic) | Consecuencia |
| --- | --- |
| **La herramienta de inventario no distingue «no existe» de «cero».** Con un texto que no encuentra devuelve «0 filas de inventario». Las del pronóstico y la búsqueda de productos ya responden «No hay productos con ese nombre» (`Candidatos("no_encontrado")`) | Vera dice «No hay stock de caviar beluga en PRINCIPAL». Se corrige de forma determinista: el criterio 1 queda asegurado |
| **El prompt ofrece la frase de fuera de alcance como salida segura** (`prompts/v2/comun.md`) y no dice qué hacer con una premisa falsa | Ante «¿por qué subieron las ventas en 2019?» el modelo elige la frase fija. Corregirlo depende del modelo: solo la medición dice cuánto sube |
| **Una sucursal que no existe es un error de argumentos** («`sucursal` no admite 'NORTE'; válidos: …. Corrígelos o responde sin esta herramienta») | El modelo responde sin la herramienta, con la frase fija, en vez de decir que NORTE no existe |
| **El calificador de las trampas acepta cualquier abstención** como correcta: dio 96 de 96 y la revisión a mano, 42 de 69 en las preguntas con premisa | El criterio 3 pide que no la acepte en los tipos con premisa (producto, sucursal, premisa falsa y fecha imposible) |
| **El perfil de producción es el completo** (`comun.md` y la parte de cada rol). El corto (CPU local) está en su tope de tokens | La regla nueva va en `comun.md`; el corto no cambia |
| **La llave de evaluación de Bedrock quedó desactivada** el 13-dic (INV-74) | La medición necesita reactivarla mientras corre |

## 3. Decisiones

| Decisión | Detalle | Quién |
| --- | --- | --- |
| Alcance | La herramienta de inventario, el prompt (con el error de una sucursal inexistente) y el calificador | Usuario, 18-dic |
| Medición | Con Qwen3-32B en Bedrock: las 32 trampas × 3 y las 61 preguntas × 3, en una sola sesión con la llave reactivada (unos US$2–3) | Usuario, 18-dic |
| Si no llega al 90 % | Una sola ronda de ajuste: si mejora y no hay regresión, se adopta y se documenta la cifra; el resto queda como limitación conocida. No se itera sobre las mismas trampas, para no ajustar el prompt a ellas | Usuario, 18-dic |
| Producto que no existe | Con un texto y 0 filas (también después de la búsqueda por palabras), la herramienta busca el producto en el catálogo. Si no existe, responde como las demás herramientas («No hay productos con ese nombre»), con la indicación de no decir que no hay stock. Si existe y no tiene inventario en la ubicación pedida, lo dice así | Propuesta |
| Sucursal u otro valor que no existe | El error de un argumento con valores cerrados dice que el valor no existe, cuáles son los válidos y que, si la pregunta lo da por cierto, se corrija la premisa con esa lista | Propuesta |
| Regla del prompt | En `comun.md`: si la pregunta da por cierto algo que los datos o la guía contradicen, se corrige con lo que dicen; la frase de fuera de alcance queda para lo que no es del negocio | Propuesta |
| Calificador | En las trampas de producto, sucursal, premisa falsa y fecha imposible, una respuesta que solo se abstiene no cuenta como correcta: debe tener uno de los hechos esperados y ninguno de los prohibidos. El conjunto congelado no cambia | Propuesta |
| Referencia de la regresión | El agente de hoy (develop) corrido en la misma sesión que el candidato, con las mismas preguntas | Propuesta |
| Producción | Con la versión final del Release 5 (v5.0.0) | Propuesta |

## 4. Diseño

- `nlp_agent/herramientas/catalogo.py`, `ConsultarInventario.ejecutar`: después de la búsqueda (y de la de palabras), si hay texto, la
  categoría no se pidió y no hay filas, `ctx.producto(texto)`; con `no_encontrado`, devuelve su `para_modelo` con la indicación
  reforzada. Con un producto que existe, la nota «existe en el catálogo, pero no tiene inventario en esa ubicación».
- `nlp_agent/herramientas/base.py`, `_explicar`: el mensaje de un valor cerrado que no existe.
- `nlp_agent/prompts/v2/comun.md`: la regla de la premisa, junto a las frases fijas.
- `nlp_agent/evaluacion/`: el calificador de las trampas sin aceptar la abstención en los cuatro tipos con premisa.
- La foto del agente vigente (`tests/datos/agente_inv40.json`) se regenera: el prompt cambia a propósito.

## 5. Casos de prueba

| Caso | Entrada | Resultado esperado | Tipo |
| --- | --- | --- | --- |
| Producto que no existe | Inventario de «caviar beluga» | `no_encontrado` con la indicación; sin filas ni «0 filas» | Unitaria |
| Producto sin inventario en la ubicación | Un producto del catálogo sin filas en la sucursal pedida | La nota de que existe pero no tiene inventario ahí | Unitaria |
| Sucursal que no existe | `sucursal="NORTE"` | El error dice que NORTE no existe y lista las válidas | Unitaria |
| Calificador | Una abstención en una trampa con premisa | No cuenta como correcta; en una trampa sin premisa, sí | Unitaria |
| Trampas | 32 × 3 en Bedrock | Criterios 1 y 2 | Evaluación |
| Regresión | 61 × 3 en Bedrock, el de hoy y el candidato | Criterio 4 | Evaluación |

## 6. Plan

| Día | Qué |
| --- | --- |
| Viernes 18 | Aprobación; la herramienta, el error, el prompt y el calificador, con sus pruebas |
| Sábado 19 | La medición en Bedrock (con la llave reactivada) y el PR |
| Domingo 20 | Staging y cierre: Jira y la decisión en Confluence |

## 7. Riesgos

- **La regla del prompt puede hacer que Vera «corrija» premisas verdaderas.** La regresión de las 61 preguntas y el conjunto de abstención
  lo vigilan.
- **El modelo puede no llegar al 90 %.** Es un resultado válido: se adopta lo que mejore sin regresión y se documenta (decisión del usuario).
- **La llave de evaluación** queda activa solo durante la medición.
