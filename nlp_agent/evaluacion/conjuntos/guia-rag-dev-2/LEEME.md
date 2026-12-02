# guia-rag-dev-2: el conjunto de decisión de la segunda ronda (INV-72, enmienda 1)

**Estado:** congelado el 1-dic-2026, antes de la primera medición.

| | |
| --- | --- |
| Preguntas | 40 (30 con respuesta, 10 sin respuesta) |
| sha256 del archivo | `79cc8633ae117c3a111fd2eb64b1d2ca01e941e03f340f1b7e6bd45e4a70804f` |
| Revisión del usuario | Aprobado sin cambios |

Antes de congelarlo no se corrió ninguna búsqueda sobre estas preguntas.

**Para qué sirve:** decide si la búsqueda híbrida de la segunda ronda entra en Vera. Es el criterio 5 de INV-72, con la regla de `docs/INV-72-rag-hibrido.md` (sección 7) y la enmienda 1. No se usa para calibrar. La primera ronda (`guia-rag-dev`) pasó a desarrollo.

**Contenido** (la misma mezcla que la primera ronda):

- **rd2-01 a rd2-30, con respuesta en la guía,** cada una con su sección esperada y una respuesta de referencia sacada del texto de la guía:
  - 8 son de estilo «¿es posible…?», marcadas en `estilo`;
  - 2 además piden datos, marcadas en `pide_datos`.
- **rd2-31 a rd2-40, sin respuesta:** cinco comparten palabras con la guía a propósito y cinco no (ver `nota`).

**Cómo se escribieron:**

- Las escribió el agente con la guía a la vista, después de ver los resultados de la primera ronda. Por eso no repiten temas ni frases de los otros conjuntos.
- Ese sesgo se declara. El usuario las revisa en Excel antes del congelamiento.
