# guia-rag-dev: el conjunto de decisión de la búsqueda híbrida (INV-72)

**Estado:** borrador del 1-dic-2026. Lo revisa el usuario antes de congelarlo. Hasta entonces no se mide: ninguna búsqueda se corre sobre estas preguntas.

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
