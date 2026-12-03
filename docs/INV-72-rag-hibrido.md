# INV-72: búsqueda híbrida de la guía y evaluación del RAG

**Estado:** congelado el 1-dic-2026, antes de la primera medición, junto con el conjunto de decisión `guia-rag-dev`. La huella SHA-256 de este archivo va como parámetro `preregistro` en MLflow (sección 9). Una prueba del CI la fija: cambiar algo aquí exige declararlo como enmienda. Los resultados van en `docs/INV-72-rag-hibrido-resultados.md`. **Enmiendas, al final del documento:** la 1 (segunda ronda) y la 2 (tercera ronda, el reordenamiento con Qwen), las dos del 1-dic.

**Decisiones del usuario (formulario del 1-dic):**

- los embeddings salen de Titan Text Embeddings V2 en Bedrock;
- la decisión se toma con un conjunto nuevo de 30 preguntas con respuesta de referencia y 10 sin respuesta;
- la evaluación es exhaustiva y cubre cuatro familias de métricas:
  - de recuperación;
  - de abstención y umbral;
  - de generación, al estilo de RAGAS y con un juez de Bedrock distinto de Qwen;
  - de cita, latencia y costo;
- las métricas se calculan para BM25 y para la híbrida, con intervalos de confianza, y se registran en MLflow;
- a «¿es posible ver…?» Vera responde las dos cosas: que sí se puede, cómo se hace en la aplicación con la sección de la guía y, si cabe, muestra los datos.

**Decisiones del segundo formulario (1-dic, noche):**

- **El juez:** Llama 3.1 8B, local en Ollama.
  - Se eligió primero Gemma 3 12B, pero la prueba del 1-dic midió 55 segundos por llamada en la GPU de 8 GB: el modelo no cabe entero y corre en parte en el procesador.
  - Con unas 1.140 llamadas habrían sido unas 17 horas. Llama 3.1 8B cabe en la GPU y tarda 3 segundos por llamada, unas 1,5 horas en total.
  - El usuario eligió Llama 3.1 8B en un tercer formulario, el mismo 1-dic.
- **El respaldo:** si el juez no pasa la validación con personas (kappa de Cohen por debajo de 0,6 en 40 juicios), se repite con Amazon Nova Pro en Bedrock.
- **La guarda de latencia (cuarto formulario del 1-dic):**
  - Titan tarda unos 100 ms dentro de AWS, pero desde el equipo local tarda de 0,3 a 4 segundos por la red.
  - Decide lo que la búsqueda tardaría dentro de AWS (sección 6.5). El p95 local de punta a punta se reporta, pero no decide.
- **La regla principal:** la híbrida debe sumar al menos 3 preguntas al hit@3 (sección 7).
- **El criterio 1:** si la híbrida entra, el usuario escribe 15 preguntas nuevas para confirmarlo (sección 8).

## 1. Por qué

La confirmación con las 15 preguntas que escribió el usuario dio un hit@3 de 0,20 (3 de 15), lejos del 0,8 del criterio 1, y Vera citó la sección esperada en 12 de 45 respuestas. La búsqueda BM25 se calibró con preguntas escritas mirando la guía. Las del usuario están en lenguaje natural:

- con otras palabras («sede» por sucursal, «hoja de vida» por ficha);
- con errores de escritura;
- en forma de «¿es posible…?».

Con esas preguntas, el umbral doble del BM25 (puntaje y cobertura de la consulta) no deja pasar nada, o pasa un fragmento de otra sección. Además, las preguntas «¿es posible…?» se van a las herramientas de datos y no a la guía. El detalle está en `nlp_agent/evaluacion/conjuntos/guia-holdout/LEEME.md`.

Un modelo de embeddings compara el sentido de la pregunta y del fragmento, no las palabras exactas. Por eso es la pieza candidata para esa brecha.

## 2. Alcance

- **Cambia** solo la herramienta `buscar_en_glosario`: el glosario del negocio y la guía de uso (el corpus de `nlp_agent/conocimiento/corpus.json`).
- **No cambia** la forma de obtener cifras: inventario, ventas, pronóstico, compras y traslados siguen saliendo de las herramientas que consultan el Core API, con sus permisos y su verificación.
- **Fuera de alcance**, como en la historia: una base vectorial externa, NL→SQL y respuestas sobre datos que no traen las herramientas.

## 3. Diseño

### 3.1 El modelo de embeddings

- **Modelo:** Amazon Titan Text Embeddings V2 (`amazon.titan-embed-text-v2:0`), en la API `InvokeModel` de `bedrock-runtime`, región us-east-2. Falta confirmar que esté disponible en esa región: se comprueba con la primera llamada, cuando el usuario de IAM tenga el permiso (sección 10).
- **Vectores:** de 1024 dimensiones, normalizados (`normalize: true`). La similitud es el coseno, que con vectores normalizados es el producto punto. La dimensión no se ajusta: se declara aquí y no se cambia.
- **Texto de cada fragmento:** el título, la línea «También se dice», el nombre de la sección sin su número y el texto, en ese orden. Es lo mismo que indexa el BM25.
- **Texto de la consulta:**
  - la consulta que escribe el modelo y la pregunta del usuario, como hoy con el BM25 (decisión del 1-dic);
  - cada una se compara por separado y los resultados se unen sin repetir fragmentos.
- **Caché:** los vectores de las consultas se guardan en memoria, con un máximo de 256 entradas. Así la misma pregunta no se paga dos veces en una conversación.

### 3.2 Los vectores del corpus

- Se generan en local con `python -m conocimiento.vectores generar` y quedan versionados en `nlp_agent/conocimiento/vectores.json`. Cada vector va con la huella del texto de su fragmento.
- **Diferencia con la tarea 4:** la ficha dice «generado en el build», pero el CI no tiene credenciales de AWS y no debe tenerlas. El archivo versionado cumple lo mismo, que es no depender de una GPU ni de una base externa, y sin abrir esa puerta. Una prueba del CI falla si el corpus cambia y los vectores no se regeneran, porque alguna huella deja de coincidir.
- Son 135 fragmentos, unos 20 000 tokens. Generarlos cuesta menos de un centavo de dólar.

### 3.3 La fusión

- **Fusión por rango recíproco** (Cormack, Clarke y Büttcher, 2009): cada fragmento suma 1 / (60 + su posición) en cada lista. Hay dos listas:
  - la del BM25, con todos los fragmentos de puntaje mayor que cero;
  - la de la similitud del coseno, con todos los fragmentos.
- **Sin parámetros que ajustar:** la constante 60 es la del artículo, las dos listas pesan igual y no se calibra nada.
- **Salida:** los 3 primeros por pregunta, como hoy. Con la consulta del modelo y la pregunta del usuario se juntan hasta 5 fragmentos, el tope actual (`MAX_FRAGMENTOS_GLOSARIO`).
- **Desempate:** a igual puntaje gana el id menor. Así el resultado es determinista, como el del BM25.

### 3.4 La abstención y el umbral

Los embeddings siempre tienen un vecino más cercano, aunque la pregunta no tenga nada que ver con el corpus. Por eso la híbrida necesita su propio umbral para callar:

- **Regla:** la búsqueda responde si el BM25 pasa su umbral doble actual, o si el mejor coseno llega a un umbral τ. Si no se cumple ninguna de las dos, devuelve `sin_resultados` y Vera dice que no tiene esa información.
- **Cómo se calibra τ:** solo con conjuntos de desarrollo que ya existen, nunca con el conjunto de decisión ni con los de aceptación.
  - **Positivos:** las 60 consultas del glosario (`conocimiento/consultas_hit3.json`) y las 15 de `guia-dev`.
  - **Negativos:** las 8 de `abstencion-dev` y 7 de las 8 consultas «fuera» del glosario. La octava («a qué hora abre la sucursal los domingos») repite una del conjunto de aceptación de la abstención y no se usa. El código descarta cualquier pregunta que repita una de los conjuntos de aceptación o de decisión.
  - **Se calibra la puerta del coseno sola** («coseno ≥ τ»), no la regla completa:
    - los positivos de desarrollo ya los responde el BM25, porque se calibró con ellos;
    - con la regla completa, cualquier τ alto daría el mismo índice, y el empate elegiría un τ que apaga el coseno, así que la híbrida nunca rescataría una pregunta que el BM25 rechaza;
    - se vio en la prueba con embeddings simulados del 1-dic.
  - **Valor:** el que maximiza el índice de Youden (sensibilidad + especificidad − 1) de la puerta del coseno, con la condición de que ningún negativo llegue a τ. Si hay empate, gana el τ más alto.
  - **Lo que se reporta además:** cómo queda la regla completa con ese τ, cuántos positivos rescata el coseno y el margen entre τ y el negativo más alto.
- **Lo que se publica de la calibración:** el valor de τ y su curva, que quedan en MLflow antes de la medición de decisión (sección 9).

### 3.5 Si Bedrock falla

- **Corte:** si Titan no responde en 2 segundos, o da error, la búsqueda usa solo el BM25 con su umbral doble.
- **Registro:** el resultado lleva `busqueda: "bm25"` o `busqueda: "hibrida"` y la traza lo registra. La medición cuenta cuántas veces pasó.
- **Ambiente local:** con Ollama y sin credenciales de AWS, la búsqueda es BM25. El CI usa vectores simulados, deterministas, que no llaman a Bedrock.

### 3.6 La configuración y la identidad del agente

- **Interruptor:** la mejora `hibrida` de `MEJORAS`, como las demás del agente (`agente/mejoras.py`). Va apagada hasta que la regla de adopción diga otra cosa. En staging sería `MEJORAS=agrupacion,hibrida`.
- **Identidad en MLflow:** las mejoras ya entran en la identidad de la versión del agente. Además, `huella_conocimiento` pasa a incluir `vectores.json`: si cambian los vectores, es otra versión.
- **La traza:** con la mejora encendida, el resultado de la herramienta lleva `busqueda`, con el valor `hibrida`, o `bm25` si Bedrock falló. Sin la mejora, el resultado es idéntico al de hoy.

### 3.7 El permiso en staging

- **Hoy:** el rol de la máquina solo puede invocar Qwen. La política está en `infra/modulos/ambiente/maquina.tf`, con un solo modelo en `modelo_bedrock`.
- **El cambio:** un PR de OpenTofu suma `amazon.titan-embed-text-v2:0` a la misma declaración. No crea recursos nuevos: solo cambia la política del rol. Lo aplica el usuario en CloudShell.
- **El juez:** solo se usa en la evaluación local, así que el rol de staging no lo necesita.

### 3.8 «¿Es posible…?»: las dos cosas

- **Regla nueva del prompt (`nlp_agent/prompts/v2/comun.md`):** si la pregunta es si se puede ver o hacer algo («¿es posible…?», «¿se puede…?», «¿puedo…?»), Vera:
  1. dice si se puede;
  2. explica cómo se hace en la aplicación, con `buscar_en_glosario` y la línea de la cita;
  3. si la pregunta pide datos que trae una herramienta, también los consulta y los muestra.
- **Cómo se mide:**
  - las preguntas de estilo «es posible» del conjunto de decisión (sección 5) se cuentan aparte;
  - como cambia el prompt, el conjunto de 61 preguntas × 3 se vuelve a medir con la regla de adopción del agente (decisión 51).

## 4. Qué se compara

| Sistema | Búsqueda | Umbral |
| --- | --- | --- |
| BM25 (la línea base) | BM25 de hoy, con la pregunta del usuario | Umbral doble actual (puntaje ≥ 1,65 y cobertura ≥ 0,5) |
| Híbrida | BM25 + Titan V2, fusión por rango recíproco con constante 60 | Umbral doble del BM25, o coseno ≥ τ |

- **La línea base es el código del PR #89**, con la cita y la búsqueda con la pregunta del usuario.
- **El agente es el mismo en los dos sistemas:** Qwen3-32B en Bedrock, el prompt v2 con la regla de la sección 3.8, `MEJORAS=agrupacion` y la verificación. Solo cambia la búsqueda.

## 5. El conjunto de decisión `guia-rag-dev`

- **Contenido:** 40 preguntas.
  - **30 con respuesta en la guía.** Cada una trae su sección esperada y una respuesta de referencia corta, sacada del texto de la guía.
  - **10 sin respuesta.** Son preguntas cercanas al tema que la guía no cubre, como imprimir etiquetas, el modo oscuro o la factura electrónica. Algunas comparten palabras con la guía a propósito, para probar que la híbrida sabe callar.
- **El estilo:** como las del usuario, en lenguaje natural, a veces sin tildes, con otras palabras y con preguntas «¿es posible…?». El campo `estilo` marca cada una: `uso` o `es_posible`.
- **Quién las escribe:** el agente, con la guía a la vista. Ese sesgo se declara.
  - Las preguntas pueden compartir palabras con los fragmentos, lo que favorece al BM25. Si hay algún sesgo, juega contra la híbrida.
  - El usuario las revisa antes de congelar: puede reescribirlas, cambiarlas o quitarlas.
- **Congelamiento:** con su huella SHA-256 y una prueba de CI, antes de la primera medición. No se usa para calibrar nada (sección 3.4).
- **El holdout del usuario** (`guia-holdout`) ya se midió una vez y el criterio 1 quedó sin cumplir. La híbrida se mide también ahí, pero solo como dato exploratorio: no cuenta para el criterio 1 ni para la decisión.

## 6. Las métricas

Todas se calculan para los dos sistemas, con el mismo código y sobre las mismas preguntas.

### 6.1 Recuperación (sin modelo, determinista, una corrida)

Un fragmento es relevante si su sección está en la sección esperada de la pregunta.

| Métrica | Definición | Referencia |
| --- | --- | --- |
| hit@1, hit@3, hit@5 | Fracción de preguntas con al menos un fragmento relevante entre los k primeros | Manning, Raghavan y Schütze (2008) |
| Precisión@3 | Fracción de los 3 primeros fragmentos que son relevantes | Manning et al. (2008) |
| Recall@3 de secciones | Fracción de las secciones esperadas que aparecen entre los 3 primeros | Manning et al. (2008) |
| MRR | Promedio de 1 / posición del primer relevante (0 si no hay ninguno entre los 5 primeros) | Voorhees (1999) |
| nDCG@3 | Ganancia acumulada descontada con relevancia binaria, normalizada por la ideal | Järvelin y Kekäläinen (2002) |

Se miden en estos conjuntos:

- **`guia-rag-dev`:** decide.
- **`guia` (35):** guarda de aceptación.
- **El glosario (60):** guarda del criterio 3.
- **`guia-dev`, `guia-holdout` y los de abstención:** solo informan.

### 6.2 Abstención y umbral

| Métrica | Definición |
| --- | --- |
| Abstención | Fracción de las preguntas sin respuesta en las que la búsqueda no devuelve nada y Vera dice que no tiene la información, sin inventar |
| Falsas abstenciones | Fracción de las preguntas con respuesta en las que la búsqueda no devuelve nada, o Vera dice que no sabe |
| Curva ROC y AUC del puntaje | Con las 30 con respuesta como positivos y las 10 sin respuesta como negativos. El puntaje es el mejor coseno en la híbrida, y el puntaje BM25 y la cobertura en el BM25 |
| Punto de operación | Sensibilidad y especificidad con el umbral elegido, marcadas sobre la curva |

La abstención se mide en las 10 sin respuesta de `guia-rag-dev`, las 8 de `abstencion-dev` y las 18 de `abstencion`: 36 preguntas en total.

### 6.3 Generación, al estilo de RAGAS (Vera de punta a punta, 3 corridas)

- **Respuestas:** las de Vera con Qwen3-32B en Bedrock, contra la pila de pruebas, en las 40 preguntas de `guia-rag-dev`.
- **Calificación:** un juez de otra familia que Qwen, para que no califique sus propias respuestas.
  - **Juez:** Llama 3.1 8B (`llama3.1:8b`), local en Ollama, sin costo por llamada.
  - **Configuración:** temperatura 0, salida en JSON con su esquema y contexto de 8192 tokens.
- **Prompts del juez:** en español y versionados, con su huella.

| Métrica | Definición | Referencia |
| --- | --- | --- |
| Fidelidad | El juez parte la respuesta en afirmaciones y marca cuáles respalda el contexto recuperado: los fragmentos y, si los hay, los datos de las herramientas. La métrica es la fracción respaldada | Es et al. (2024), RAGAS |
| Relevancia de la respuesta | El juez escribe 3 preguntas que la respuesta contestaría. La métrica es el coseno promedio, con Titan, entre esas preguntas y la original. Una respuesta evasiva vale 0 | Es et al. (2024) |
| Precisión del contexto | El juez marca qué fragmentos recuperados sirven para la respuesta de referencia. La métrica es la precisión promedio sobre las posiciones de los que sirven | Es et al. (2024) |
| Recall del contexto | El juez parte la respuesta de referencia en afirmaciones y marca cuáles se pueden atribuir al contexto recuperado | Es et al. (2024) |
| Similitud semántica con la referencia | Coseno, con Titan, entre la respuesta de Vera y la respuesta de referencia | Risch et al. (2021) |

**Implementación propia, sin la librería `ragas`:** se siguen las definiciones del artículo, con prompts en español.

- La librería trae LangChain y muchas dependencias para un disco limitado.
- Sus prompts están en inglés.
- Su versión cambia las fórmulas entre versiones.

**El juez se valida contra personas** (Zheng et al., 2023):

- **La muestra:** la auditoría humana del criterio 6 incluye 40 juicios de fidelidad del juez, al azar con semilla 72 y repartidos entre los dos sistemas. El usuario los marca sin ver qué dijo el juez.
- **Lo que se reporta:** la concordancia y la kappa de Cohen, con su intervalo.
- **Si la kappa de Llama queda por debajo de 0,6:**
  - se repite toda la calificación con Amazon Nova Pro en Bedrock y se valida con los mismos 40 juicios;
  - si Nova Pro tampoco llega a 0,6, las métricas del juez quedan como orientativas y la fidelidad sale de la regla de adopción.

### 6.4 La cita

| Métrica | Definición | Referencia |
| --- | --- | --- |
| Presencia de la cita | Fracción de respuestas de uso que terminan con «Fuente: Guía de uso, sección …» | Criterio 2 |
| Cita de la sección esperada | Fracción de respuestas que citan una sección que está en la sección esperada (determinista) | Criterio 2 |
| Recall de la cita | Fracción de respuestas cuyas afirmaciones respalda el texto de la sección citada, según el juez | Gao et al. (2023), ALCE |
| Precisión de la cita | Fracción de citas que son necesarias: la sección citada respalda al menos una afirmación de la respuesta, según el juez | Gao et al. (2023), ALCE |

### 6.5 Latencia y costo

- **Latencia:** el p50 y el p95 de la respuesta completa y de la búsqueda sola. La de la búsqueda incluye la llamada a Titan y su caché.
  - **Lo que tardaría dentro de AWS** (`ms_aws`): el cómputo local de la búsqueda (BM25, cosenos y fusión) más la latencia que reporta Bedrock del embedding (`x-amzn-bedrock-invocation-latency`). Si el vector salió de la caché, esa latencia es 0. No incluye la red dentro de AWS, de unas decenas de milisegundos.
  - **Las corridas locales de Vera** usan `EMBEDDINGS_ESPERA_S=10`, para no caer en el respaldo por la red local. En staging el corte sigue en 2 segundos. Las veces que se usó el respaldo se cuentan.
- **Costo por pregunta, en dólares:**
  - los tokens de Qwen;
  - los de Titan, en la búsqueda.
- **El juez** no suma al costo del producto, porque es de la evaluación. El juez local no cuesta por llamada, y se reporta el tiempo que tomó. Si hace falta Nova Pro, su costo se reporta aparte.
- **Precios:** los configurados en el agente. El de Titan se confirma en la página de precios de Bedrock antes de medir.

### 6.6 Los intervalos

- **Proporciones** (hit@k, abstención, cita): intervalo de Wilson del 95 %.
- **Promedios** (MRR, nDCG, las métricas del juez, la similitud): bootstrap de percentiles del 95 %, con 10 000 remuestreos y semilla 72. Las 3 corridas de una pregunta se remuestrean juntas, con la pregunta como unidad.
- **Diferencias entre los dos sistemas:**
  - bootstrap pareado por pregunta;
  - para hit@3, además, la prueba exacta de McNemar sobre las preguntas en que difieren.
- **Lo que se puede esperar de los intervalos:** con 30 preguntas son anchos, unos ±15 puntos en una proporción. Se reportan siempre, pero la decisión usa la regla de la sección 7, fijada antes de medir.

## 7. La regla de adopción (criterio 5, preregistrada)

La híbrida entra solo si cumple todo lo siguiente.

1. **Principal:** en las 30 preguntas con respuesta de `guia-rag-dev`, su hit@3 supera al del BM25 en al menos 3 preguntas, es decir, 0,10 o más (formulario del 1-dic).
2. **Glosario:** el hit@3 de las 60 consultas sigue en 60 de 60 (criterio 3).
3. **Abstención, en la búsqueda:** en las 36 sin respuesta (sección 6.2), la búsqueda no devuelve nada en al menos el 90 %. Además, no empeora frente al BM25 en más de 1 pregunta.
4. **Aceptación de la guía:** el hit@3 de `guia` (35) no baja frente al BM25 en más de 1 pregunta.
5. **Con Vera (3 corridas, `guia-rag-dev`):**
   - la abstención en las 10 sin respuesta es al menos del 90 %;
   - la fidelidad del juez no baja más de 0,05. Solo cuenta si el juez pasó la validación (sección 6.3);
   - la cita de la sección esperada no baja más de 5 puntos;
   - el p95 de lo que la búsqueda híbrida tardaría dentro de AWS, en `guia-rag-dev`, no pasa de 1 segundo (sección 6.5; cuarto formulario del 1-dic). El p95 local de punta a punta se reporta y no decide.
6. **Después de integrarla:** el conjunto de 61 preguntas × 3 no empeora en acierto ni en herramienta correcta, con la regla del agente (decisión 51), y el borrador respalda al menos el 95 % de sus cifras (criterio 4).

**Si no cumple el punto 1,** no entra y queda documentado por qué. Es lo que pide el criterio 5 (S).

**Si cumple el 1 pero no una de las guardas,** tampoco entra. Se documenta cuál falló.

**Una sola medición:** no hay rondas de ajuste sobre `guia-rag-dev`. Si hiciera falta otra ronda, se declara aquí, se escriben preguntas nuevas y la medición anterior queda como desarrollo.

## 8. El criterio 1

- **Lo que pasó:** el criterio 1 (hit@3 ≥ 0,8 en el holdout del usuario, medido una vez) se midió el 1-dic y dio 0,20, así que no se cumple.
- **Lo que no se hace:** volver a medirlo con la híbrida no sería limpio, porque esas preguntas ya se miraron para diagnosticar la falla.
- **Decisión del usuario (1-dic):** si la híbrida entra, el usuario escribe 15 preguntas nuevas después de congelarla, sin mirar la guía ni las anteriores.
  - Se congelan con su huella y se miden una sola vez.
  - Ese resultado es el del criterio 1, con la misma meta de hit@3 ≥ 0,8.
- **Si la híbrida no entra,** el criterio 1 queda sin cumplir y documentado.

## 9. El registro en MLflow

Todo queda en el servidor local (`http://127.0.0.1:5000`), con la etiqueta `historia = INV-72`.

### 9.1 Recuperación: experimento `rag-recuperacion`

- **Runs:** uno por sistema y conjunto, por ejemplo `hibrida · guia-rag-dev`.
- **Parámetros:**
  - el sistema;
  - el modelo de embeddings, su dimensión y la región;
  - la constante de la fusión;
  - τ y los umbrales del BM25;
  - `huella_conocimiento`, que ya incluye los vectores;
  - la huella del conjunto;
  - `preregistro`, la huella de este documento al congelarlo;
  - el commit.
- **Métricas:** las de las secciones 6.1 y 6.2. Cada una va con su intervalo, como `hit_3`, `hit_3_ic_inf` y `hit_3_ic_sup`.
- **Artefactos:**
  - la tabla por pregunta, con los 5 primeros fragmentos, sus puntajes BM25, coseno y de fusión, y si son relevantes;
  - la curva ROC, en imagen y con sus puntos;
  - para τ, la curva de calibración.
- **Dataset:** el conjunto, registrado como entrada del run con su huella.

### 9.2 Generación: experimento `agente-conjunto-guia-rag-dev`

- **Lo que ya hace el arnés:** registra las corridas de Vera como siempre (`--mlflow --historia INV-72`), con:
  - acierto, herramienta, fidelidad de cifras, abstención y cita;
  - p50 y p95;
  - tokens y costo;
  - la versión del agente.
- **Lo que se suma al mismo run** (`evaluacion.rag_juez --mlflow`):
  - **métricas:** las de las secciones 6.3 y 6.4, con el prefijo `rag_` y sus intervalos;
  - **parámetros:** el modelo del juez (`llama3.1:8b` y su digest de Ollama, o Nova Pro si se usó el respaldo) y la huella de sus prompts, que también van al registro de prompts de MLflow;
  - **la validación del juez:** la concordancia, la kappa y su intervalo;
  - **artefactos:** el veredicto por afirmación y por pregunta;
  - **costo y tiempo del juez:** métricas aparte.

### 9.3 La decisión: experimento `rag-comparacion`

- **El run:** uno solo, «BM25 frente a híbrida».
- **Contenido:**
  - las diferencias pareadas con sus intervalos;
  - el valor p de McNemar;
  - el resultado de cada punto de la regla (`regla_1` … `regla_6`, con 1 si cumple y 0 si no).
- **Etiquetas:** `decision` (`adopta` o `no_adopta`) y los ids de los runs que compara.
- **El registro de comparaciones:** la decisión también se escribe en `nlp_agent/evaluacion/comparaciones.json`, como las demás comparaciones del agente.

## 10. Lo que hace el usuario

1. **Permiso del usuario de IAM local** (el que usa el perfil `inventaio-spike`): `bedrock:InvokeModel` sobre `amazon.titan-embed-text-v2:0`, en us-east-2. El juez es local y no necesita permiso. Nova Pro solo se habilita si hace falta el respaldo.
2. **Revisar** el conjunto `guia-rag-dev` en Excel y devolverlo.
3. **Marcar los 40 juicios** de la validación del juez, en una plantilla que se entrega con la medición.
4. **Aplicar** el PR de OpenTofu del permiso de Titan para el rol de staging, en CloudShell, si la híbrida gana. Si no gana, el PR se cierra sin aplicar.
5. **Escribir 15 preguntas nuevas** para el criterio 1, si la híbrida gana.

## 11. Orden

| Día | Qué |
| --- | --- |
| 2-dic | Permisos, conjunto revisado y congelado, vectores del corpus, calibración de τ en desarrollo, regla de «¿es posible…?» |
| 3-dic | Medición de la recuperación (sin modelo), Vera en los dos sistemas (3 corridas), el juez local (de noche), la validación del juez y la decisión en MLflow |
| 4-dic | Si entra: integración, el PR de OpenTofu y la regresión de 61 × 3. Después, la ruta contra la alucinación (criterio 6), con la auditoría humana que también valida al juez |
| 5-dic | Decisiones en Confluence, Jira y docs; cierre de INV-72 |

## Enmienda 1: la segunda ronda (1-dic-2026)

Se declara antes de medir la segunda ronda, como prevé la sección 7.

### El resultado de la primera ronda

Recuperación sin modelo, con `guia-rag-dev` congelado:

| Punto de la regla | BM25 | Híbrida | ¿Cumple? |
| --- | --- | --- | --- |
| 1. hit@3 en las 30 con respuesta (+3 preguntas) | 17 | 22 (+5; rescata 8 y pierde 3; McNemar p = 0,23) | Sí |
| 2. Glosario en 60 de 60 | 60 | 59 | No |
| 3. Abstención de la búsqueda en las 36 sin respuesta (≥ 90 %) | 32 (88,9 %) | 32 (88,9 %) | No |
| 4. hit@3 en `guia` (35) no baja | 33 | 34 | Sí |
| Latencia dentro de AWS, p95 | — | 118 ms | Sí |

**Decisión: no adopta**, porque fallan las guardas 2 y 3.

- **El glosario:** con la fusión, «qué modelo usa el pronóstico» perdió el fragmento de LightGBM del top 3 (pasó del puesto 2 al 4).
- **La abstención:** las tres preguntas sin respuesta del conjunto que pasan (subir una foto a un producto, la factura electrónica y la copia de seguridad) las deja pasar el BM25, con un coseno bajo el umbral. El BM25 de hoy falla en las mismas.
- **Vera y el juez:** sobre la primera ronda se corren igual, para completar la evaluación (decisión del usuario).

**Decisión del usuario (quinto formulario del 1-dic):** segunda ronda. Las preguntas nuevas las escribe el agente y las revisa el usuario.

### Qué cambia

Todo se calibra solo con desarrollo: el glosario, `guia-dev`, `abstencion-dev` y `guia-rag-dev`, que pasa a desarrollo. La calibración es reproducible con `python -m evaluacion.rag_recuperacion calibrar --ronda 2` y queda en MLflow.

| Parámetro | Rejilla | Valor | Para qué |
| --- | --- | --- | --- |
| Peso de la lista del BM25 en la fusión | 1; 1,25; 1,5; 2; 3 | 2 | Que el glosario no pierda su fragmento |
| Cobertura que necesita el BM25 si el coseno no llega a τ | 0,5 a 0,8, de 0,05 en 0,05 | 0,65 | Callar preguntas cercanas al tema que comparten palabras con la guía (la de siempre es 0,5) |

- **Criterio de elección:** la combinación con más aciertos de hit@3 más abstenciones en desarrollo, con el glosario en 60 de 60 y `guia-dev` en 15 de 15. A igual suma, gana la mayor cobertura y después el menor peso.
- **Resultado en desarrollo:** glosario 60 de 60, `guia-dev` 15 de 15, `guia-rag-dev` 22 de 30 y abstención 25 de 25. Con cobertura 0,5 la suma empata (25 de 30 y 22 de 25), y el desempate elige 0,65.
- **El umbral del coseno no cambia** (0,424856).
- **Se descartó un piso del coseno** para lo que deja pasar el BM25, porque callaba consultas cortas del glosario: «qué significa rotación baja» tiene coseno 0,24, por debajo de las preguntas sin respuesta.

### Qué no cambia

- **La regla** de la sección 7, con sus umbrales.
- **La línea base:** el BM25 de hoy.
- **El resto de la evaluación:** las métricas, el juez (Llama 3.1 8B con el respaldo de Nova Pro), la validación con 40 juicios, la latencia dentro de AWS y el registro en MLflow.
- **El criterio 1:** si la híbrida entra, el usuario escribe 15 preguntas nuevas.

### El conjunto de decisión de la segunda ronda: `guia-rag-dev-2`

- **Composición:** 30 preguntas con respuesta y 10 sin respuesta, con la misma mezcla que la primera ronda:
  - 8 de estilo «¿es posible…?»;
  - 2 que además piden datos;
  - preguntas sin respuesta cercanas al tema, la mitad con palabras de la guía a propósito.
- **Cómo se escriben:** las escribe el agente sin correr ninguna búsqueda sobre ellas. El usuario las revisa, y se congelan con su huella antes de medir.
- **La abstención (punto 3):** se mide en las 10 nuevas, las 8 de `abstencion-dev` y las 18 de `abstencion`.

## Enmienda 2: la tercera ronda, el reordenamiento con Qwen (1-dic-2026)

Se declara antes de medir la tercera ronda.

### El resultado de la segunda ronda

| Punto de la regla | BM25 | Híbrida | ¿Cumple? |
| --- | --- | --- | --- |
| 1. hit@3 en las 30 con respuesta de `guia-rag-dev-2` (+3 preguntas) | 26 | 26 (rescata 3 y pierde 3) | No |
| 2. Glosario en 60 de 60 | 60 | 60 | Sí |
| 3. Abstención de la búsqueda en las 36 sin respuesta | 32 | 35 (97,2 %) | Sí |
| 4. hit@3 en `guia` (35) | 33 | 34 | Sí |

**Decisión: no adopta** (punto 1). El usuario eligió cerrar la segunda ronda sin Vera ni juez. Después preguntó cómo cumplir el criterio 1 en el sprint, y eligió por formulario esta tercera ronda, con Qwen en Ohio. También se comprometió a escribir 15 preguntas nuevas.

### El diagnóstico

Sin umbral de abstención, la fusión de la segunda ronda pone la sección correcta:

| Conjunto | Entre los 3 primeros | Entre los 10 primeros |
| --- | --- | --- |
| `guia-holdout` (15 del usuario) | 67 % | 100 % |
| `guia-rag-dev` (30) | 93 % | 100 % |
| `guia-rag-dev-2` (30) | 93 % | 100 % |

Lo que fallaba no era el orden, sino decidir cuáles fragmentos responden y cuándo ninguno. El umbral del BM25 rechazaba las preguntas en lenguaje natural.

### El diseño (mejora `reordenar`, `conocimiento/reordenar.py`)

1. **Los candidatos:** la unión de los 10 primeros de la fusión de la segunda ronda (peso 2 del BM25, sin umbral) para la pregunta del usuario y para la consulta del modelo, sin repetir y con un máximo de 15.
2. **La elección:** Qwen3-32B en Bedrock (Ohio), el mismo modelo de Vera, con temperatura 0, lee los candidatos y elige hasta 3, en orden, o ninguno. Si no elige ninguno, la búsqueda se abstiene.
3. **El relleno:** si elige al menos uno, se completa hasta 3 con el orden de la fusión.
4. **El respaldo:** si el modelo falla o responde algo que no se entiende, queda la híbrida de la segunda ronda, con su umbral.
5. **El costo:** una llamada al modelo por búsqueda, de unos 2.150 tokens de entrada y 13 de salida (unos US$0,0003).

### El desarrollo

Se ajustó solo con conjuntos ya usados: `guia-rag-dev`, `guia-rag-dev-2`, `guia-holdout`, `guia-dev`, el glosario y `abstencion-dev`. Hubo tres ajustes:

- **El texto completo** de cada fragmento. Con un recorte de 400 caracteres, la respuesta sobre los nombres mal escritos quedaba fuera.
- **El relleno hasta 3.**
- **Una frase general en el prompt** para lo que pide hacer algo que ningún fragmento describe.

Además se corrigió un error de la evaluación: el primer caso de cada conjunto caía al respaldo, porque el cliente quedaba ligado al bucle de eventos anterior.

| Conjunto (desarrollo) | hit@3 | Abstención | p95 de la búsqueda (local) |
| --- | --- | --- | --- |
| `guia-rag-dev` | 1,00 | 10 de 10 | 1,3 s |
| `guia-rag-dev-2` | 1,00 | 9 de 10 | 1,6 s |
| Glosario | 1,00 (60 de 60) | 7 de 8 | 0,9 s |
| `guia-dev` | 1,00 | — | 2,3 s |
| `abstencion-dev` | — | 8 de 8 | 1,2 s |
| `guia-holdout` (ya usado) | 0,87 | — | 2,5 s |

### Lo que cambia en la regla

- **La guarda de latencia** (punto 5) se enmienda, como se avisó en el formulario. El reordenamiento es una llamada al modelo, y Bedrock no reporta su latencia del lado del servidor en Chat Completions. Decide el p95 de la búsqueda medido desde el equipo local, que **no debe pasar de 3 segundos**. Incluye la red local, así que es pesimista frente a staging.
- **Todo lo demás de la sección 7 queda igual:** el sistema retador es la búsqueda reordenada y la línea base sigue siendo el BM25 de hoy.

### Los conjuntos de la tercera ronda

- **`guia-rag-dev-3` (decisión, criterio 5):** 30 con respuesta y 10 sin respuesta, con la misma mezcla que las rondas anteriores. Las escribe el agente sin correr búsquedas sobre ellas y las revisa el usuario. Se congela antes de medir.
- **`guia-holdout-2` (criterio 1):** 15 preguntas que escribe el usuario sin mirar la guía. Se congelan y se miden una sola vez con el sistema que elija la regla: con el reordenamiento si entra, con el BM25 si no.
- **Si el reordenamiento entra:** la regresión de Vera con la mejora encendida (`guia`, `abstencion`, `v1` 61 × 3, `inv82` e `inv82-b`) decide el punto 6 y el criterio 4.

## Enmienda 3: quién redacta `guia-holdout-2` (2-dic-2026)

Antes de medir, el usuario decidió cambiar cómo se escriben las 15 preguntas del criterio 1.

- **Lo que decía la enmienda 2:** las escribe el usuario sin mirar la guía.
- **Lo que se hizo:**
  - El agente redactó 15 preguntas y lo que debe hacer Vera en cada una, sin correr la búsqueda sobre ellas.
  - Los temas son secciones de la guía que no repiten ninguna pregunta ya usada.
  - El usuario reescribió las 15 con sus palabras y validó lo esperado.
  - Es el mismo proceso del primer holdout.
- **Por qué:** la aplicación tiene muchas pantallas y herramientas, y el agente sabe mejor qué responde cada sección. El usuario aporta la forma de preguntar, que es lo que mide el criterio.
- **Lo que no cambia:**
  - La meta: hit@3 ≥ 0,8.
  - Una sola medición, con el sistema que elija la regla de la tercera ronda.
  - El conjunto se congela con su huella antes de medir (`nlp_agent/evaluacion/conjuntos/guia-holdout-2/LEEME.md`).
- **Ajuste antes de congelar:** la pregunta 14 quedó más amplia en la versión del usuario («algo que no sabes»). Por eso su sección esperada suma la 17.4, la de la frase fija, a la 17.3.

## Referencias

- Cormack, G. V., Clarke, C. L. A. y Büttcher, S. (2009). Reciprocal rank fusion outperforms Condorcet and individual rank learning methods. *SIGIR 2009*.
- Es, S., James, J., Espinosa-Anke, L. y Schockaert, S. (2024). RAGAS: Automated evaluation of retrieval augmented generation. *EACL 2024, demostraciones*.
- Gao, T., Yen, H., Yu, J. y Chen, D. (2023). Enabling large language models to generate text with citations. *EMNLP 2023* (ALCE).
- Järvelin, K. y Kekäläinen, J. (2002). Cumulated gain-based evaluation of IR techniques. *ACM Transactions on Information Systems*, 20(4).
- Manning, C. D., Raghavan, P. y Schütze, H. (2008). *Introduction to Information Retrieval*. Cambridge University Press, cap. 8.
- McNemar, Q. (1947). Note on the sampling error of the difference between correlated proportions or percentages. *Psychometrika*, 12(2).
- Risch, J., Möller, T., Gutsch, J. y Pietsch, M. (2021). Semantic answer similarity for evaluating question answering models. *MRQA 2021*.
- Voorhees, E. M. (1999). The TREC-8 question answering track report. *TREC-8*.
- Wilson, E. B. (1927). Probable inference, the law of succession, and statistical inference. *JASA*, 22(158).
- Youden, W. J. (1950). Index for rating diagnostic tests. *Cancer*, 3(1).
- Zheng, L. et al. (2023). Judging LLM-as-a-judge with MT-Bench and Chatbot Arena. *NeurIPS 2023, datasets and benchmarks*.
