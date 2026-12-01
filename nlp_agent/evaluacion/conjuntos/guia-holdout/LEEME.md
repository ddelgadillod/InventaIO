# Conjunto `guia-holdout` · Confirmación de la guía de uso (INV-72, criterio 1)

Son 15 preguntas de «cómo hago», «por qué sale esta cifra» y «cómo uso Vera», cada una con una o más secciones
esperadas de la guía. Responden al criterio 1 de INV-72: hit@3 de al menos 0,8, medido una sola vez y sin ajustar
después. Con el agente se mide también la cita de la sección.

**Escritas con ayuda del agente: no es una confirmación limpia.** El usuario pidió el 1-dic-2026 que el agente
redactara un borrador. Después reescribió 11 con sus palabras y validó las 15. El agente escribió la guía y sus
sinónimos, así que la cifra puede salir más alta que con preguntas que nadie del equipo hubiera visto.

| Dato | Valor |
| --- | --- |
| Congelado | 1-dic-2026, antes de medir |
| sha256 del archivo | `df1ac0da9961b333f3b4c977af1711096ae0b4707357dca4663b3f67ed395657` |
| Tipos | A (cómo hago algo) ×7, B (por qué sale una cifra) ×4, C (cómo uso Vera) ×4 |
| Roles | gerente, administrador de sucursal y administrador de bodega |

| Id | Tipo | Rol | Pregunta | Sección esperada |
| --- | --- | --- | --- | --- |
| hg-01 | A | gerente | Es posible ver cuánto vendió cada sede este año, mes por mes. ¿Cómo? | 12.5, 16.1 |
| hg-02 | B | admin_sucursal | Hay algun cambio entre ventas pasadas y recientes? | 12.5, 12.2 |
| hg-03 | C | admin_bodega | Quiero saber si vera puede recuperar la hoja de vida o reporte de un producto como el precio, cuánto hay y cuánto se va a vender | 16.1 |
| hg-04 | A | admin_sucursal | Cómo puedo ver los productos en rojo para mi sucursal? | 12.3 |
| hg-05 | B | gerente | ¿Por qué el Dashboard dice que tengo tantos productos en riesgo? ¿De dónde sale ese número? | 11.2, 12.2 |
| hg-06 | A | admin_bodega | como puedo pasar a ver las alertas desde el celular? | 12.1, 12.10 |
| hg-07 | C | admin_sucursal | si escribo parte del nombre de un producto es posible encontrarlo? | 12.3, 16.1 |
| hg-08 | A | admin_sucursal | Quiero saber si es posible obtener un reporte de productos que se sugieren trasladar desde bodega | 12.7, 16.1 |
| hg-09 | A | admin_sucursal | Es posible ver las alertas de IA exclusivamente | 21.2, 12.4 |
| hg-10 | B | admin_bodega | por qué una compra me sale urgente si todavía me queda producto? | 11.4 |
| hg-11 | C | gerente | Es posible obtener el historico comparativo de ventas de als distintas sucursales en distintos años? | 16.1 |
| hg-12 | A | admin_sucursal | puedo buscar productos por codigo de factura o codigo de barras? | 12.3 |
| hg-13 | B | gerente | A que se refieren cantidades negativas en existencia | 11.5, 11.2 |
| hg-14 | C | admin_sucursal | Desde cuando se cuenta el pronostico de venta de un producto? | 17.2, 11.1, 10.3 |
| hg-15 | A | gerente | Puedo ver las compras mas importantes y que se deben hacer ya? | 12.7, 11.4 |

- **Qué se mide:**
  - **hit@3, sin modelo:** alguno de los 3 primeros fragmentos que devuelve la búsqueda con la pregunta es de una
    sección esperada. La meta es al menos 0,8 (criterio 1).
  - **Con el agente:** que la respuesta cite una sección esperada (criterio `cita`).
- **No se usa para ajustar.** Después de medir no se cambian la guía, los sinónimos ni la búsqueda mirándolas.

## Resultado (1-dic-2026, medido una sola vez después de congelar)

- **hit@3 sin modelo: 3 de 15 (0,20).** El criterio 1 pide al menos 0,8: **no se cumple.** En 11 de las 15 la
  búsqueda no devuelve nada: con la forma natural de preguntar («¿es posible…?», «exclusivamente», faltas de
  ortografía) el mejor fragmento no pasa el umbral doble de la búsqueda léxica (decisión 49), aunque la sección
  existe.
- **Con Vera** (Qwen3-32B en Bedrock, pila de pruebas, 3 corridas, versión de la cita de la sección): cita la sección
  esperada en 12 de 45 respuestas (27 %) y consulta la guía en 17 de 45. Las preguntas «¿es posible…?» y «¿puedo…?»
  las toma como pedidos de datos. La fidelidad queda en 100 %.
- Lo que se cambie después para la búsqueda (por ejemplo, la híbrida de la tarea 3) se mide con otros datos; si se
  vuelve a correr este conjunto, se reporta como contaminado.
