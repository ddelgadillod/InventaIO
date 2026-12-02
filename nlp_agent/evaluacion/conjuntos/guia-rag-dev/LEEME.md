# guia-rag-dev: el conjunto de decisión de la búsqueda híbrida (INV-72)

**Estado:** congelado el 1-dic-2026, antes de la primera medición.

| | |
| --- | --- |
| Preguntas | 40 (30 con respuesta, 10 sin respuesta) |
| sha256 del archivo | `ba4a884e785f0f02f090316cec6f3a53d88ae1f85a1449407b943b0b9fb58c0d` |
| Revisión del usuario | Reescribió rd-01, rd-05, rd-09 y rd-11; las demás quedaron como estaban |
| Cambio del agente después de la revisión | La respuesta de referencia de rd-11 se amplió a lo que ahora pregunta («y cómo se interpretan»), con el texto de la guía |

Antes de congelarlo no se corrió ninguna búsqueda sobre estas preguntas.

**Para qué sirve:** decide si la búsqueda híbrida (BM25 más Titan Text Embeddings V2) entra en Vera. Es el criterio 5 de INV-72, con la regla de adopción preregistrada en `docs/INV-72-rag-hibrido.md`, sección 7. No se usa para calibrar nada: el umbral del coseno se calibra con el glosario, `guia-dev` y `abstencion-dev`.

**Contenido:**

- **rd-01 a rd-30, con respuesta en la guía:**
  - cada una trae la sección esperada (`seccion_esperada`) y una respuesta de referencia corta, sacada del texto de la guía (`respuesta_referencia`);
  - el juez usa esa respuesta para medir el recall del contexto y la similitud semántica.
- **rd-31 a rd-40, sin respuesta:**
  - son preguntas cercanas al tema que la guía no cubre;
  - algunas comparten palabras con la guía a propósito, para probar que la búsqueda sabe callar (ver `nota`).
- **Estilo:**
  - `es_posible` marca las preguntas «¿es posible…?», «¿se puede…?» y «¿puedo…?», que se cuentan aparte;
  - `pide_datos` marca las que además piden cifras que trae una herramienta. Vera responde las dos cosas (decisión del usuario del 1-dic).

**Cómo se escribieron:**

- Las escribió el agente con la guía a la vista, en el estilo de las 15 del usuario (`guia-holdout`): lenguaje natural, a veces sin tildes y con otras palabras.
- Ese sesgo se declara. Si las preguntas comparten palabras con los fragmentos, el favorecido es el BM25, así que, si hay sesgo, juega contra la híbrida.
- El usuario las revisa en Excel antes del congelamiento.
