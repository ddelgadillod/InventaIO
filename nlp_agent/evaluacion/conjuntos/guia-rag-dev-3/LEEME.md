# guia-rag-dev-3: el conjunto de decisión de la tercera ronda (INV-72, enmienda 2)

**Estado:** congelado el 2-dic-2026, antes de la primera medición.

| | |
| --- | --- |
| Preguntas | 40 (30 con respuesta, 10 sin respuesta) |
| sha256 del archivo | `73757057b67a1735ae0e9d0df6ed62cb66c181dd5bc8f2ca734c797a6b27518d` |
| Revisión del usuario | Aprobado sin cambios |

Antes de congelarlo no se corrió ninguna búsqueda sobre estas preguntas.

**Para qué sirve:** decide si el reordenamiento con Qwen (tercera ronda) entra en Vera. Es el criterio 5 de INV-72, con la regla de `docs/INV-72-rag-hibrido.md` (sección 7) y la enmienda 2. No se usa para ajustar nada. Las rondas anteriores (`guia-rag-dev` y `guia-rag-dev-2`) pasaron a desarrollo.

**Contenido** (la misma mezcla que la primera ronda):

- **rd3-01 a rd3-30, con respuesta en la guía,** cada una con su sección esperada y una respuesta de referencia sacada del texto de la guía:
  - 8 son de estilo «¿es posible…?», marcadas en `estilo`;
  - 2 además piden datos, marcadas en `pide_datos`.
- **rd3-31 a rd3-40, sin respuesta:** cinco comparten palabras con la guía a propósito y cinco no (ver `nota`).

**Cómo se escribieron:**

- Las escribió el agente con la guía a la vista, después de ver los resultados de las dos primeras rondas. Por eso no repiten temas ni frases de los otros conjuntos.
- Ese sesgo se declara. El usuario las revisa en Excel antes del congelamiento.
