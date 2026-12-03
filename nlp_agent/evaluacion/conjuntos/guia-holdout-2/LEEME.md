# guia-holdout-2: la confirmación del criterio 1 en la tercera ronda

**Estado:** congelado el 2-dic-2026, antes de medir. Se mide una sola vez.

| | |
| --- | --- |
| Preguntas | 15 (6 de cómo hacer algo, 5 de por qué sale así, 4 de cómo funciona Vera) |
| sha256 del archivo | `ee6ef4054ae8c88436eede7fb5b54b5cf4ce50083579981523fa31e42d4a36d1` |
| Revisión del usuario | Las 15 reescritas con sus palabras, sin observaciones a lo esperado |

Antes de congelarlo no se corrió ninguna búsqueda ni a Vera sobre estas preguntas.

## Para qué

Confirma el criterio 1 de INV-72: la búsqueda de la guía debe encontrar la sección correcta entre las tres primeras en al menos el 80 % de las preguntas (hit@3 ≥ 0,8). Se mide con el sistema que elija la regla de la tercera ronda: el reordenamiento si entra, el BM25 si no (`docs/INV-72-rag-hibrido.md`, enmiendas 2 y 3).

## Cómo se hizo

- **Decisión del usuario (2-dic, enmienda 3):** el agente redactó las preguntas y lo que debe hacer Vera; el usuario las reescribió con sus palabras y validó lo esperado. Es el mismo proceso del primer holdout.
- **Temas:** 15 secciones de la guía que no repiten ninguna de las preguntas ya usadas en `guia`, `guia-dev`, `guia-holdout`, `guia-rag-dev`, `guia-rag-dev-2` ni `guia-rag-dev-3`.
- **Roles:** 5 del gerente, 7 de administradores de sucursal y 3 del administrador de bodega. Dos son de «¿es posible…?».
- **Ajuste antes de congelar:** la pregunta 14 quedó más amplia en la versión del usuario («algo que no sabes» en vez de «algo que no está en la guía»). Por eso su sección esperada suma la 17.4, la frase fija, a la 17.3.

## Campos

- `pregunta`: la versión del usuario, la que se mide.
- `pregunta_agente`: el borrador del agente, como registro.
- `seccion_esperada`: cuenta como acierto cualquiera de las listadas entre los tres primeros fragmentos.
- `respuesta_referencia` y, en `nota`, lo que debe hacer Vera.
