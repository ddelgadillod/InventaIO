# NLP Agent · Arquitectura y operación

El agente conversacional de InventAI/o: responde en español sobre el inventario usando un modelo de lenguaje **autoalojado** con Ollama (D22: ninguna API externa de LLM). Historias: INV-30 (servicio y modelo), INV-31 (conocimiento y conjunto de referencia), INV-32 (herramientas), INV-33 (prompts) e INV-36 (API de chat). Requerimientos y decisiones: [`INV-30-requerimientos.md`](INV-30-requerimientos.md) y [`SPRINT-6-requerimientos.md`](SPRINT-6-requerimientos.md).

Estado al 19 de octubre de 2026: el servicio (INV-30) responde con `qwen3:8b` y **consulta los datos con 8 herramientas de solo lectura sobre el Core API** (INV-32, catálogo y decisiones en [`INV-32-requerimientos.md`](INV-32-requerimientos.md); medición y guía de pruebas en [`INV-32-herramientas-agente.md`](INV-32-herramientas-agente.md)). INV-33 (24-oct) agrega el prompt v2.1 por rol, la verificación de la respuesta antes de mostrarla, el historial por presupuesto y las sugerencias en `done` (flujo, decisiones y mediciones en [`INV-33-prompts-flujo.md`](INV-33-prompts-flujo.md)).

**INV-40 (18 al 20-nov, Qwen3-32B en Bedrock).** Decisiones y mediciones en [`INV-40-requerimientos.md`](INV-40-requerimientos.md).

- **Catálogo.** Pasa a 12 herramientas (el límite es 14):
  - la nueva `productos_mas_vendidos`;
  - `periodo` visible en las ventas, con meses por nombre;
  - `origen` y `destino` en los traslados;
  - los resúmenes piden una sola llamada sin sucursal.
- **Verificador.** Suma cuatro reglas:
  - etiquetas sin consultar;
  - «no hay» sin consultar;
  - «la mayoría» sobre una lista parcial;
  - «sin datos con contenido», que ahora está activa.
- **Prompt.** Lleva los siete ajustes que dejó INV-67 y la regla de despacho de bodega.
- **Búsqueda.** `buscar_en_glosario` busca también en la guía de uso (`docs/GUIA-USO.md`) y la respuesta cita la sección.
- **Evaluación.** Hay conjuntos nuevos: `inv40`, `guia` y `abstencion`, cada uno con su parte de desarrollo.
- **Ampliación del 18-nov.**
  - `ficha_producto` y `precios_y_margenes` llevan el catálogo a 14 herramientas.
  - El pronóstico dice la ventana que cubre frente a hoy y el promedio por día hábil. Con el servicio de INV-62 usa `fecha_operacion`, la ventana y los días sin datos que trae la respuesta.
  - El evento `data` pasa a la versión 1.2, con `tarjetas` y `grafico` opcionales, que el chat dibuja con recharts encima de la tabla plegada.
  - Hay un conjunto nuevo, `inv40-b`.

## Arquitectura

```
Navegador ──▶ Nginx (web) ──▶ Core API /api/chat (INV-36: JWT, permisos, límites)
                                    │  Authorization del usuario + X-Request-Id
                                    ▼
                              nlp-agent :8002 (interno) ──▶ Ollama :11434
                                    │
                                    └─▶ herramientas de INV-32 ──▶ Core API, con el mismo token
```

- **Una sola puerta (N3, D12).** El navegador nunca llega al agente: pasa por el Core API, que valida el token y los permisos. Ni el compose ni Nginx publican el 8002.
- **Sin credenciales propias (criterio 6).** El agente no tiene `POSTGRES_*` ni usuario del Core API. Cada herramienta consulta el Core API con el token de quien pregunta, así que el agente ve lo mismo que esa persona, ni más ni menos.
- **Sin texto en los registros (Ley 1581).** Se registra el `request_id`, el resultado y la duración; nunca el contenido de los mensajes. Por cada herramienta, una línea con su nombre, estado, código y milisegundos, sin argumentos ni resultados. El registro de URLs de httpx queda en WARNING porque las consultas llevan lo que escribió el usuario.

## Código

| Ruta | Qué hace |
| --- | --- |
| `nlp_agent/main.py` | `crear_app()`, `/health` y `/ready` |
| `nlp_agent/core/config.py` | Configuración por variables de entorno |
| `nlp_agent/llm/cliente.py` | `ClienteLLM` (interfaz) y `ClienteOllama` (API nativa `/api/chat`, W11): respuesta normal, stream, llamadas a herramientas, métricas y errores con código |
| `nlp_agent/llm/bedrock.py` | INV-67: `ClienteBedrock`, la misma interfaz sobre Chat Completions de Amazon Bedrock, firmada con SigV4 (botocore). Traduce los mensajes del bucle al formato de la API, acumula los tokens y reintenta 429 y 503 antes de responder |
| `nlp_agent/llm/proveedor.py` | INV-67: `crear_cliente()`, que elige Ollama o Bedrock con `LLM_PROVEEDOR` |
| `nlp_agent/llm/razonamiento.py` | Quita el razonamiento (`<think>…</think>`) aunque venga partido entre fragmentos |
| `nlp_agent/chat/` | `POST /chat`: validación, eventos SSE del contrato v1 y tiempo máximo |
| `nlp_agent/agente/bucle.py` | Bucle de herramientas (INV-32, T11): hasta 3 rondas en streaming y una final sin herramientas; eventos `tool`, `data` y `token`. Con INV-33 retiene la respuesta final, la verifica, reintenta una vez y si falla da el respaldo (Z1, Z9). Lo usa también el arnés |
| `nlp_agent/agente/prompt.py` | Prompt de sistema por versión (`v1` de INV-32 o `v2`), rol y perfil (Z3, Z8) |
| `nlp_agent/agente/fidelidad.py` | INV-33: el verificador (cifras sin respaldo, total omitido y fecha), el cierre con la fecha de los datos y la respuesta de respaldo (Z2, Z4, Z9). El calificador del arnés usa el mismo (Z12) |
| `nlp_agent/agente/historial.py` | INV-33: recorte del historial por presupuesto de tokens, por turnos completos (Z7) |
| `nlp_agent/agente/sugerencias.py` | INV-33: hasta 3 preguntas de seguimiento según la herramienta usada, para `done` (Z6) |
| `nlp_agent/agente/mejoras.py`, `entidades.py` | INV-33: las mejoras del 23 y 24-oct, cada una con su interruptor, **apagadas** (`MEJORAS`, §5 de `INV-33-prompts-flujo.md`) |
| `nlp_agent/herramientas/` | Catálogo v1 (`catalogo.py`), base común y validación tolerante (`base.py`), resolución de productos, sucursales y categorías (`contexto.py`), cliente del Core API (`core_api.py`) y formato es-CO (`formato.py`). INV-72 suma `analisis.py`: las conclusiones, la tabla, la gráfica y las etiquetas del análisis de ventas de `historial_ventas` (ver abajo) |
| `nlp_agent/prompts/` | `v0/`, el del esqueleto (sin datos); `v1/`, el de INV-32, congelado; y `v2/` de INV-33: `comun.md`, una parte por rol y `corto.md` para el perfil corto |
| `nlp_agent/conocimiento/` | INV-31: el glosario (negocio, y pronóstico y modelos) en fragmentos y su búsqueda BM25 (`bm25.py`), con las consultas de hit@3. Desde INV-40, también la guía de uso. `corpus.json` se genera desde `docs/GLOSARIO.md` y `docs/GUIA-USO.md` |
| `nlp_agent/evaluacion/` | Arnés, conjuntos, constructor del v1, calificación y reporte (`docs/PLN-conjunto-referencia.md`). INV-40 suma los conjuntos `inv40`, `guia` y `abstencion` (cada uno con su parte de desarrollo) y los criterios `abstiene` y `cita` |

## Rutas

| Ruta | Respuesta |
| --- | --- |
| `GET /health` | `200 {"status": "ok", "servicio": "nlp-agent", "version"}` si el proceso vive, aunque Ollama no esté. Es el `HEALTHCHECK` y lo único que verifica el CI |
| `GET /ready` | `200 {"status": "listo", "modelo", "version_ollama", "version"}`, o `503 {"status": "no_listo", "modelo", "motivo"}` con `ollama_no_alcanzable` o `modelo_no_descargado` |
| `POST /chat` | Solo lo llama el Core API (`/api/chat/message`, INV-36). SSE con `meta`, `tool`, `data`, `token`… y `done` o `error` al final, y `: ping` cada 15 s de silencio. Contrato v1.1 en la §4.3 de `INV-30-requerimientos.md`: desde INV-33, `done` trae `fidelidad`, `respaldo`, `sugerencias` y `turnos_recortados`. Exige `Authorization` (401 sin él); 422 si la petición no cumple los límites |

**Contrato v1.2 del evento `data` (INV-40).** Suma dos campos opcionales; un cliente que no los conoce los ignora.
- **`tarjetas`:** una lista de `{etiqueta, valor, detalle?, tono}`. `valor` va ya formateado en es-CO; `tono` es neutro, ok, atencion o critico.
- **`grafico`:** `{tipo, x, series: [{clave, etiqueta}], datos, unidad, referencias?}`.
  - `tipo` es barras, barras_h, linea o apiladas.
  - `datos` lleva números, no texto, para poder dibujarlos.
  - `unidad` es «$», «unidades», «kg», «productos» o «alertas».
- **Dónde está:** lo arma `herramientas/base.py` (`tabla`, `tarjeta` y `grafico`) y lo dibuja `frontend/src/components/chat/BloqueDatos.jsx`.

Códigos del evento `error`: `llm_no_disponible`, `modelo_no_descargado`, `solicitud_invalida` (por ejemplo, razonamiento pedido a un modelo que no lo tiene), `respuesta_invalida` y `tiempo_agotado`.

## Configuración

Todo por variables de entorno (`.env.example`):

| Variable | Por defecto | Para qué |
| --- | --- | --- |
| `LLM_PROVEEDOR` | `ollama` | INV-67: `ollama` o `bedrock` (ver «El modelo en Amazon Bedrock») |
| `OLLAMA_BASE_URL` | `http://localhost:11434` fuera de Docker; `http://host.docker.internal:11434` en el compose | Dónde está Ollama |
| `LLM_MODELO` | `qwen3:8b` (decidido en el spike, ver `docs/INV-30-nlp-agent-service.md`); con Bedrock, `qwen.qwen3-32b-v1:0` (`runtime`) o `qwen.qwen3-32b` (`mantle`) | Tag fijo del modelo, o el id del modelo en Bedrock |
| `LLM_NUM_CTX` | 8192 | Contexto; con 8 GB de VRAM no puede crecer sin límite |
| `LLM_KEEP_ALIVE` | `30m` | Tiempo que el modelo queda cargado; la primera carga tarda de 7 a 77 s |
| `LLM_TEMPERATURA`, `LLM_TOP_P`, `LLM_SEMILLA` | 0, 1, 42 | Respuestas lo más repetibles posible; aun así Ollama no repite exacto |
| `LLM_RAZONAMIENTO` | `false` | W4. Con `true`, un modelo sin razonamiento (llama3.1) da `solicitud_invalida` |
| `LLM_TIMEOUT_S` | 120 | Tiempo máximo de una respuesta |
| `LLM_TOPE_RESPUESTA` | 2048 | Tokens por ronda (`num_predict`): corta una generación desbocada (INV-33) |
| `CHAT_PING_S` | 15 | Silencio tras el que `/chat` envía el comentario SSE `: ping` (X5-c de INV-36): la carga del modelo en frío calla hasta 64 s |
| `CORE_API_URL` | `http://api:8000` | Para las herramientas de INV-32 |
| `CORE_API_TIMEOUT_S` | 100 | Tiempo máximo de cada llamada al Core API. Desde INV-78 cubre las recomendaciones de compras en frío (hasta ~52 s en el servicio de predicción, más el Core API) y deja unos 20 s para el modelo dentro de los 120 s del chat |
| `MAX_MENSAJES`, `MAX_CARACTERES_MENSAJE` | 13 y 2.000 | Límites de `/chat`, los mismos que valida el Core API (X2) |
| `PROMPT_VERSION` | `v2` | `v1` es el prompt congelado de INV-32 (INV-33, Z3) |
| `PERFIL_PROMPT` | `completo` | `corto` para CPU: en la GPU da la misma calidad con un p95 30 % menor (Z8) |
| `FIDELIDAD_RETENER` | `true` | Verifica la respuesta antes de mostrarla; con `false`, transmite sin verificar (Z1) |
| `HISTORIAL_PRESUPUESTO` | 1.500 (500 con el perfil corto) | Tokens del historial (Z7) |
| `MEJORAS` | `ninguna` | Interruptores de INV-33 separados por coma, o los grupos `activas` y `final` |
| `EMBEDDINGS_ESPERA_S` | 2 | INV-72: espera máxima de Titan por búsqueda; si se pasa, la búsqueda de la guía queda con el BM25 |
| `BEDROCK_REGION` | `us-east-2` | INV-67: región de Bedrock y de la firma; Ohio, la del staging (D-R3) |
| `BEDROCK_ENDPOINT` | `runtime` | INV-67: `runtime` (`bedrock-runtime…/openai/v1`) o `mantle` (`bedrock-mantle…/v1`) |
| `BEDROCK_PRECIO_ENTRADA`, `BEDROCK_PRECIO_SALIDA` | 0,15 y 0,60 | INV-67: US$ por millón de tokens, para el costo que calcula el arnés |
| `BEDROCK_CUERPO_EXTRA` | `{}` | INV-67: campos JSON que se agregan a cada petición a Bedrock (B14) |

`LLM_NUM_CTX`, `LLM_KEEP_ALIVE`, `LLM_RAZONAMIENTO` y `OLLAMA_BASE_URL` solo valen para Ollama. Con Bedrock, `LLM_TOPE_RESPUESTA` es `max_tokens` y la semilla no se envía.

Variables del servidor de Ollama (en `scripts/ollama_wsl.sh` y en el servicio `ollama`):
- `OLLAMA_NUM_PARALLEL=1` y `OLLAMA_MAX_LOADED_MODELS=1`: un modelo cargado y una petición a la vez.
- `OLLAMA_KEEP_ALIVE=30m`.
- `OLLAMA_NO_CLOUD=1`: apaga los modelos «cloud» de Ollama, que corren en servidores externos.

## El modelo en Amazon Bedrock (INV-67)

Con `LLM_PROVEEDOR=bedrock`, el agente usa `ClienteBedrock` en lugar de Ollama; el bucle, los prompts y las herramientas no cambian. Decisiones en `docs/INV-67-requerimientos.md`.

- **API:** Chat Completions compatible con OpenAI. La ficha de Qwen3-32B lista ahí las herramientas y no en Converse (B1).
- **Credenciales:** la cadena estándar de AWS (variables, `AWS_PROFILE` o el rol de la EC2). Nunca en el repositorio, en `.env` ni en el compose. En local, el perfil `inventaio-spike` con permiso solo para invocar el modelo.
- **Permisos:** `bedrock:InvokeModel` e `InvokeModelWithResponseStream` con `runtime`; `bedrock-mantle:CreateInference` con `mantle`.
- **`/ready`:** no llama al modelo, porque lo consulta el Core API: revisa que haya credenciales. Si el modelo no existe en la región, el primer chat responde `modelo_no_descargado`.
- **Datos:** las preguntas y los resultados de las herramientas van a Bedrock, dentro de la cuenta de AWS (D26). El registro de invocaciones de Bedrock queda apagado.

```bash
cd nlp_agent
AWS_PROFILE=inventaio-spike LLM_PROVEEDOR=bedrock uvicorn main:app --port 8012          # el agente contra Bedrock
AWS_PROFILE=inventaio-spike INVENTAIO_CLAVE_PRUEBA=… python -m evaluacion.correr --proveedor bedrock \
    --conjunto v1 --core-api http://localhost:8000 --verificar --entorno nube-us-east-2-v1 # el arnés
python -m evaluacion.comparar --base <línea base>.jsonl --nuevo <corrida>.jsonl            # la regla de B2
```

## Dónde corre Ollama (N6)

### Modo 1 · Nativo en WSL, con la GPU (desarrollo, W1)

**Instalación sin sudo (W2).** Ollama v0.40.5 en `~/.local/ollama`:

```bash
mkdir -p ~/.local/ollama/descarga && cd ~/.local/ollama/descarga
curl -fL -C - -o ollama.tar.zst https://github.com/ollama/ollama/releases/download/v0.40.5/ollama-linux-amd64.tar.zst
curl -fsL -o sha256sum.txt https://github.com/ollama/ollama/releases/download/v0.40.5/sha256sum.txt
grep ollama-linux-amd64.tar.zst sha256sum.txt   # debe coincidir con: sha256sum ollama.tar.zst
cd .. && tar --use-compress-program=unzstd -xf descarga/ollama.tar.zst && rm -r descarga
```

Antes de descargar, revisar el espacio en C: (`df -h /mnt/c`). El 15 de octubre, el disco lleno dejó la extracción a medias y Ubuntu en solo lectura.

**Uso:**

```bash
bash scripts/ollama_wsl.sh iniciar     # también: detener, estado
bash scripts/descargar_modelos_llm.sh qwen3:8b qwen3:4b-instruct-2507-q4_K_M llama3.1:8b
docker compose up -d --build nlp-agent
```

El script ata Ollama a `127.0.0.1:11434`. Con `0.0.0.0`, Ollama escucha en `[::]` y WSL solo reenvía el puerto a Windows por `::1`. Docker Desktop, en cambio, manda `host.docker.internal` al `127.0.0.1` de Windows, así que el contenedor recibe «connection refused» (medido el 16 de octubre). Con `127.0.0.1` el agente lo alcanza y el puerto no queda expuesto a ninguna red.

**Probar los modelos a mano:**

```bash
~/.local/ollama/bin/ollama run qwen3:8b --think=false --verbose
```

Muestra la velocidad después de cada respuesta. Dentro del chat, `/set think` y `/set nothink` cambian el razonamiento, y `/bye` sale.

### Modo 2 · Contenedor `ollama` del perfil `llm` (el de la nube)

```bash
# CPU
OLLAMA_BASE_URL=http://ollama:11434 docker compose --profile llm up -d ollama nlp-agent
# GPU NVIDIA visible para Docker (en este equipo lo está)
OLLAMA_BASE_URL=http://ollama:11434 docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile llm up -d ollama nlp-agent
# Modelos, en el volumen ollama_modelos (idempotente)
OLLAMA_CMD="docker compose exec -T ollama ollama" bash scripts/descargar_modelos_llm.sh qwen3:8b
```

La imagen es `ollama/ollama:0.40.5`, fijada por digest; ocupa unos 3,8 GB más los modelos. Por el espacio en disco, este modo se verifica una vez, al final del sprint.

## Modelos

Descargados el 16 de octubre de 2026 (Q4_K_M) y probados en la GPU (RTX 5050 Laptop, 8 GB) con una pregunta corta. **No es el spike:** sus resultados y la decisión del modelo están en `docs/INV-30-nlp-agent-service.md`.

| Modelo | Digest | Disco | VRAM con ctx 8k | Carga en frío | Generación | Lectura del prompt |
| --- | --- | --- | --- | --- | --- | --- |
| `qwen3:8b` | `500a1f067a9f` | 5,2 GB | 6,2 GB | 77 s (incluye la preparación de CUDA de la primera vez) | ~50 tok/s | ~1.700 tok/s |
| `qwen3:4b-instruct-2507-q4_K_M` | `0edcdef34593` | 2,5 GB | 3,9 GB | 7 s | ~86 tok/s | ~2.500 tok/s |
| `llama3.1:8b` | `46e0c10c039e` | 4,9 GB | 5,8 GB | 11 s | ~52 tok/s | ~165 tok/s |

Observaciones para el spike:
- `llama3.1:8b` dio respuestas de distinta longitud en dos corridas con temperatura 0 y semilla fija.
- Ollama marca «thinking» en el 4B Instruct-2507, pero no razonó.

## Conocimiento: el glosario de negocio (INV-31) y la guía de uso (INV-40)

**La guía de uso (INV-40).**
- **Fuente.** `docs/GUIA-USO.md` tiene 63 fragmentos de los capítulos de uso y de cifras de la guía del cliente (Partes II y III), revisados contra la aplicación del 18-nov. Cada uno lleva la sección de la guía en PDF, la fecha y sinónimos, sin cifras ni nombres del negocio. `test_guia.py` compara sus números con las reglas del código.
- **Búsqueda.** Es el mismo índice del glosario, con la guía a 0,8 de peso. Responde si el mejor fragmento tiene un puntaje de al menos 1,65 y cubre al menos el 50 % de la masa IDF de la consulta. Antes de cortar a 6 letras quita la «s» final, y después del recorte, la terminación de verbo o la vocal final.
- **Calibración.** Se hizo solo con datos de desarrollo:
  - glosario 60/60 y fuera de él 8/8;
  - `guia-dev` 15/15;
  - `abstencion-dev` 8/8.
- **Aceptación de la guía.** Se midió una vez: 31/35 antes de la ronda declarada y 33/35 después. La confirmación limpia es el holdout del usuario.

**La cita de la sección (INV-72, tarea 2; decisiones del usuario del 1-dic).** La respuesta de uso termina con la sección
de la guía que trajo la búsqueda («Fuente: Guía de uso, sección 12.7 Recomendaciones»):
- **La herramienta:** `buscar_en_glosario` devuelve, en cada fragmento de la guía, la sección (`seccion`) y la línea que
  la cita (`cita`), lista para copiar.
  - Busca con la consulta que escribe el modelo y también con la pregunta del usuario (`Contexto.pregunta`), hasta 5
    fragmentos: el modelo suele acortarla a una o dos palabras («pronóstico») y así solo aparecía el glosario.
- **El código** (`agente/fidelidad.py`, `con_cita`): si la respuesta no nombra ninguna de las secciones que trajo la
  búsqueda, le agrega la línea de la primera. Si la respuesta dice que no tiene la información, no agrega nada.
- **Las preguntas sobre Vera:** si la pregunta nombra a Vera o le pregunta si recuerda, y Vera responde de memoria, el
  bucle consulta la guía antes de responder (`Resumen.guia_por_codigo`), como con una llamada escrita como texto.
  «¿Puedes…?» queda fuera, porque también lo usan las preguntas de datos.
- **El prompt v2** pone primero la regla de distinguir una pregunta de datos de una de uso y de consultar la guía en las
  de uso.
- **Medición** (Qwen3-32B en Bedrock, pila de pruebas al 31-dic-2025, 3 corridas):

  | Conjunto | Antes (versión desplegada) | Después |
  | --- | --- | --- |
  | `guia` (aceptación), cita de la sección esperada | 15/35 (43 %, 1 corrida) | 94/105 (90 %) |
  | `guia`, herramienta correcta | 23/35 (66 %) | 100/105 (95 %) |
  | `guia-dev`, cita | — | 38/45 (84 %) |
  | `abstencion` | — | 100 % |
  | v1 (61 × 3) con equivalencias, frente a la base | acierto 88,5 % (ronda 5) | 89,1 % (+2,7 puntos \[−2,7; +8,7\]), cumple la regla |

  La consulta por código actuó en 9 de las 150 respuestas de la guía (las preguntas sobre Vera) y en ninguna del v1.

`buscar_en_glosario` responde qué significa un término o cómo funciona una regla, con su fuente, sin llamar al Core API.

- **Fuente:** `docs/GLOSARIO.md`, en dos partes (Negocio, y Pronóstico y modelos, 68 términos), un término por sección `##` con su regla, un ejemplo de la foto, la fuente y «También se dice» (las palabras con que la gente pregunta).
- **Al cambiarlo:** `python -m conocimiento.construir` regenera `nlp_agent/conocimiento/corpus.json`, que es lo que va en la imagen. La imagen se construye con el contexto `nlp_agent/` y no ve `docs/`. La prueba `test_conocimiento.py` falla si el JSON no corresponde al documento o si una cifra del glosario ya no es la del código.
- **Búsqueda:** BM25 propio, sin dependencias.
  - Las palabras van sin acentos, sin palabras vacías y recortadas a 6 letras; el título y «También se dice» pesan más.
  - Devuelve 3 fragmentos, o `sin_resultados` si el mejor no pasa el umbral doble de INV-40 (puntaje y cobertura por IDF; antes, el 60 % de las palabras). Así el agente dice que no tiene la información en vez de inventarla.
- **Medición:** hit@3 sobre `conocimiento/consultas_hit3.json` (60 consultas): 1,0. Las 8 preguntas de fuera del glosario dan `sin_resultados`.

**El reordenamiento de la búsqueda (INV-72, tercera ronda; adoptado el 2-dic).** Con `MEJORAS=...,reordenar`,
`buscar_en_glosario` busca así (`conocimiento/hibrida.py` y `conocimiento/reordenar.py`):
1. **Candidatos:** la búsqueda híbrida, BM25 más Titan Text Embeddings V2 con fusión por rangos, sin umbral. Toma los 10
   primeros de la pregunta del usuario y los 10 de la consulta del modelo, sin repetir y hasta 15.
2. **Elección:** Qwen3-32B (el modelo de Vera, en Ohio) lee el texto completo de los candidatos y elige hasta 3, en
   orden, o ninguno. Si no elige ninguno, Vera dice que no tiene esa información. Si elige al menos uno, se completa
   hasta 3 con el orden de la fusión.
3. **Respaldo:** si Qwen falla o responde algo que no se entiende, queda la híbrida con su umbral. Si Titan falla o tarda
   más de `EMBEDDINGS_ESPERA_S`, queda el BM25 de siempre.
- **Los vectores** de los fragmentos están en `conocimiento/vectores.json` (Titan, 1.024 dimensiones):
  - se regeneran con `python -m conocimiento.vectores generar` cuando cambia el corpus;
  - `python -m conocimiento.vectores comprobar` y una prueba avisan si quedaron desactualizados.
- **Permisos:** `bedrock:InvokeModel` sobre Titan V2 en us-east-2, que va en OpenTofu, además del permiso de Qwen.
- **Costo y tiempo:** unos US$0,0003 por búsqueda; p95 de 1,7 s medido desde el equipo local.
- **Medición y decisión:** `docs/INV-72-rag-hibrido.md` (el preregistro) y `docs/INV-72-rag-hibrido-resultados.md`. La
  sección correcta entre las 3 primeras: 30 de 30 en el conjunto de decisión (antes, 17) y 14 de 15 en las preguntas
  nuevas del usuario (antes, 3 de 15).

## Trazabilidad en MLflow (INV-31)

Las corridas del arnés (conjuntos v0 y v1) se registran en un MLflow **local**, en WSL. No va en la imagen ni en el CI.

```bash
pip install -r nlp_agent/requirements-evaluacion.txt        # una vez, en ~/venvs/inventaio
bash scripts/mlflow_wsl.sh iniciar                           # http://127.0.0.1:5000 · datos en ~/.local/mlflow
cd nlp_agent
python -m evaluacion.correr --modelo qwen3:8b --conjunto v1 --mlflow --historia INV-33
python -m evaluacion.registro_mlflow evaluacion/resultados/<carpeta>/*.jsonl --historia INV-xx   # Colab o corridas viejas
```

- **Dónde quedan los resultados (INV-72):** las corridas del modo real traen respuestas de Vera y resultados de
  herramientas con datos del negocio, así que el arnés las escribe por defecto en `evidencias/resultados-agente/`
  (privado, fuera del repositorio), con la misma estructura de carpetas. En `nlp_agent/evaluacion/resultados/` quedan
  solo las de datos sintéticos y las mediciones de velocidad, y `.gitignore` impide versionar ahí un `*_real*.jsonl`.
  - Los 82 resultados reales que estaban en el repositorio se pasaron allí el 26-nov-2026. El historial de git todavía
    los tiene.
  - El registro busca la línea base de cada conjunto primero en la carpeta privada.
  - Las pruebas del CI usan copias depuradas de cuatro de ellos (`nlp_agent/tests/datos/resultados/`, hechas con
  `tests/datos/depurar_resultados.py`): sin el texto, los resultados ni los argumentos, con las mismas métricas.
  - Las comparaciones guardan la ruta de sus archivos. Si un archivo cambia de carpeta, `comparar --manifiesto --mlflow`
    pone al día las rutas del mismo run, porque la huella sale del contenido.

- **Dónde verlos:** la interfaz de MLflow 3 puede abrir los experimentos en la vista GenAI, donde están las trazas. Los runs están en «Model training» (selector arriba a la izquierda) o directo en `http://127.0.0.1:5000/#/experiments/<id>/runs`. En «Columns» se agregan las métricas (acierto, herramienta, `acierto_bloque_*`) para compararlas.
- **Qué trae cada run:**
  - **descripción:** métricas frente a las metas, acierto por bloque, comparación con la línea base, preguntas que fallan, advertencias y cómo reproducirlo;
  - **métricas `base_*`:** diferencia pareada del acierto con su IC 95 % frente a la línea base de su conjunto y datos;
  - **métricas `cumple_meta_*` y `tasa_*`:** si cumple cada meta y la tasa de cada criterio;
  - **dataset:** el conjunto con su huella;
  - **artefactos:** el `.jsonl`, `reporte.md`, `por_pregunta.csv` y `fallas.md` (cada pregunta que falla, con lo esperado y lo que respondió).

  Las líneas base llevan la etiqueta `linea_base` y están en `LINEAS_BASE` de `registro_mlflow.py`. `--actualizar` completa los runs ya registrados.
- **Secciones documentadas** (`python -m evaluacion.documentar_mlflow`; con `--mlflow` corre solo):
  - **Prompts:** descripción, archivo, commits, huella y alias;
  - **Datasets:** todos los conjuntos con experimento, un registro por pregunta (INV-72; antes, el v0 y el v1);
  - **Agent versions:** una versión por cada combinación de modelo, prompt, catálogo, código, mejoras y verificación,
    con sus runs y métricas (ver «Historia del agente»).

- **Trazas (INV-33, M2):** cada pregunta × corrida es una traza ligada a su run: las rondas del modelo (LLM) y las
  llamadas (TOOL) con argumentos y resultado (sin pesos), la calificación de cada criterio como evaluación y lo
  esperado como expectativa. Se arman después de la corrida con lo que guardó el arnés (`evaluacion/trazas_mlflow.py`;
  con `--mlflow` corre solo); los tiempos de cada ronda son aproximados. En la pestaña «Traces» del experimento o
  del run se filtran por las etiquetas `pregunta`, `bloque`, `acierto` y `datos`. El agente en producción no se
  instrumenta (fase 2).
- **Experimentos:** `agente-conjunto-v0`, `agente-conjunto-v1` y los tres holdouts de INV-33, `agente-conjunto-holdout`, `-holdout-2` y `-holdout-3` (15 preguntas cada uno, congeladas antes de medir, solo con datos reales y sin línea base; ver el `LEEME.md` y el `PREREGISTRO.md` de cada uno en `nlp_agent/evaluacion/conjuntos/`). Un run por archivo de resultados, con parámetros, métricas (también por bloque y por tipo), artefactos y la etiqueta `historia`.
- **Tipo de corrida (M3):** la etiqueta `tipo` es `completa`, `sonda` (con `--preguntas`), `smoke` o
  `recalificacion`; solo las completas se comparan con la línea base. Se filtran con `tags.tipo = 'completa'`.
- **Procedencia (M4):** cada run lleva el commit y la rama (`mlflow.source.git.*`) y `git_sucio` (cambios sin
  commit, sin contar los resultados). En los runs anteriores al 21-oct no hay; en los del 21-oct se dedujo por la
  hora y lo dice `git_nota`.
- **Pruebas sin modelo (M1):** el experimento `inventaio-pruebas` guarda un run por suite y ejecución: pytest del
  agente, pytest del Core API en su contenedor y cada colección Postman con newman, con el commit, la historia, las
  cifras, las fallas en la nota y el reporte (JUnit, o un resumen de newman sin las respuestas):

  ```bash
  bash scripts/bd/pila_pruebas.sh levantar          # la foto de pruebas (31-dic-2025) en el puerto 8012
  cd nlp_agent
  INVENTAIO_ESPERAS=../evidencias/esperas/montos_foto_2025-12-31.json python -m evaluacion.pruebas_mlflow --historia INV-33
  ```

  La API y las colecciones van por defecto contra la pila de pruebas. Desde INV-82 los montos en pesos no están en el
  repositorio: con `INVENTAIO_ESPERAS` se comprueban contra el archivo privado y el run lleva `montos_privados=sí`;
  sin él, esas verificaciones se saltan.
- **Prompts:** los usados quedan en el registro de prompts y ligados al run.
- **Sin duplicados:** registrar dos veces el mismo archivo no lo duplica.
- **Por qué solo local:** los runs del modo real llevan respuestas con datos reales, así que el registro rechaza servidores que no sean locales (D22, N9). Colab no ve este servidor: sus archivos se registran después.

### Historia del agente (INV-72)

Desde INV-72, MLflow guarda la evolución del agente y no solo sus corridas:

- **Qué es una versión del agente:** el modelo, el prompt, el catálogo, el razonamiento, el código del agente, su
  conocimiento, las mejoras encendidas y la verificación. Si cambia una de esas partes, es otra versión.
  - El código se resume en `huella_codigo`, que cubre `agente/` y `herramientas/` (`evaluacion/version_agente.py`) y
    tiene en cuenta los cambios sin commit.
  - Las corridas viejas no la guardaron. La toman de su commit, y la etiqueta `huella_codigo_de` dice de cuál y si había
    cambios sin commit.
  - El conocimiento se resume en `huella_conocimiento`: el corpus que consulta Vera (`conocimiento/corpus.json`, que se
    arma desde la guía de uso y el glosario) y el código de la búsqueda (`conocimiento/*.py`). Cambiar la guía cambia
    lo que Vera responde aunque el código del agente sea el mismo (por ejemplo, la guía sin IVA del PR #82). Desde el
    1-dic-2026; las corridas anteriores la toman de su commit, como la del código.
  - `mejoras` es otro parámetro del run: «ninguna» o la lista encendida, por ejemplo `agrupacion`.
- **Corrida incompleta:** si una corrida se detiene antes de tiempo, queda con `tipo` igual a `incompleta` y no se compara.
- **Comparaciones (`tipo` igual a `comparacion`):** cada comparación pareada con su base es un run en el experimento de la
  corrida nueva.
  - Trae las métricas de las dos corridas, la diferencia con su intervalo, si cumple la regla de no bajar y los enlaces
    a los dos runs (`compara_base`, `compara_nuevo`).
  - Con equivalencias, la corrida nueva recibe también `acierto_equivalencias`.
  - Las comparaciones que decidieron cada historia están en `evaluacion/comparaciones.json`. Cada una usa las
    equivalencias del commit con que se decidió (`equivalencias_de`).
- **Evolución (experimento `agente-evolucion`):** un run por versión del agente, en el orden en que se midió por primera
  vez.
  - Las métricas son las de cada conjunto (`acierto_v1`, `acierto_inv82`, `acierto_equivalencias_v1`…).
  - La nota dice qué cambió frente a la versión anterior: las partes de la versión y los commits, los PR y las historias
    que tocaron el código o el prompt, sacados de git.
  - Las versiones del agente (Agent versions) de cada experimento llevan su número (`version`) y lo que cambió.
- **Conjuntos:** se documentan todos los que tienen experimento. Los hechos que están fuera del repositorio (inv82,
  inv82-b) entran sin cifras en pesos si `INVENTAIO_HECHOS_DIR` los encuentra.
- **Despliegues (experimento `inventaio-despliegues`):**
  - un run por cada despliegue de develop a staging que hizo GitHub Actions, con el commit, el PR, la historia, el
    resultado, el código y el conocimiento del agente desplegado, las mejoras que enciende y las versiones de la
    evolución que coinciden;
  - un run por cada prueba de humo del chat (`tipo` igual a `humo-chat`): preguntas al chat desplegado, ligadas al
    despliegue de su commit, con lo que respondió sin cifras en pesos.
  - Los despliegues anteriores al trabajo automático (24-nov) se hacían a mano y no aparecen.

```bash
cd nlp_agent
export INVENTAIO_HECHOS_DIR=~/InventaIO/evidencias/INV-72-vera     # los hechos de inv82 e inv82-b
python -m evaluacion.registro_mlflow evaluacion/resultados/*/*.jsonl ../evidencias/resultados-agente/*/*.jsonl \
    --actualizar                                                    # completa los runs viejos
python -m evaluacion.comparar --manifiesto --mlflow                 # las comparaciones de cada historia
python -m evaluacion.documentar_mlflow                              # conjuntos, versiones y evolución
python -m evaluacion.documentar_mlflow --reconstruir                # si cambia qué cuenta como versión (respaldar antes)
python -m evaluacion.despliegues_mlflow                             # los despliegues de Actions que falten
python -m evaluacion.despliegues_mlflow --actualizar                # sus versiones, tras reconstruir la evolución
INVENTAIO_CLAVES_PRUEBA=~/.config/inventaio/claves-staging.json python -m evaluacion.humo_chat \
    --url https://<staging> --salida ~/InventaIO/evidencias/humo-chat/<fecha>.json --mlflow --historia INV-xx
```

Las trazas del chat de staging no llegan aquí: MLflow es local y staging corre en AWS (D22).

## Análisis de ventas (INV-72, recibido de INV-82)

`historial_ventas` responde consultas compuestas en una sola llamada, sobre `GET /api/reportes/ventas/analisis` del Core API.
El diseño está en `docs/INV-82-requerimientos.md`, secciones 4.4 a 4.8.

- **Cuándo:** con `por`, `y_por`, `anios`, `grupo`, `orden`, `menor_primero` o `comparar`, o por mes, trimestre o año sin
  `dias`. Sin ellos, la herramienta se comporta como antes: los últimos 30 días, `dias`, el `periodo` solo o las ventanas de 15
  días hábiles de un producto.
- **Parámetros:**
  - `por` y `y_por`: una o dos dimensiones (año, trimestre, mes, sucursal, categoría o producto); `por` acepta también las dos
    separadas por coma;
  - `anios`: repite el `periodo` en los últimos N años («los septiembre de los últimos 3 años»). Cada año va en su fila:
    sin una dimensión de tiempo, el año se agrega primero («por sucursal» pasa a año y sucursal). Con dos dimensiones que no
    son de tiempo, la llamada se rechaza y el modelo la corrige. Mes y trimestre ya llevan el año;
  - `grupo`: suma todos los productos que coinciden con `producto`, hasta 50;
  - `orden` y `menor_primero`: el mayor o el menor primero;
  - `comparar`: el mismo periodo un año antes y la variación. Con el año como dimensión no se pide: cada año ya se compara
    con el anterior en las conclusiones, y la comparación del total sumaba todos los años contra todos los corridos uno.
  - Por producto trae los 20 de mayor venta. No hay `limite`: el catálogo debía seguir dentro del presupuesto de tokens del
    perfil corto.
- **Al modelo le llegan `conclusiones` calculadas por el código** sobre las filas devueltas:
  - el total;
  - la fila con más y con menos venta y unidades, con su participación;
  - el mayor y el menor margen;
  - la variación entre años y, con dos dimensiones, el máximo de cada valor de la otra. Si la otra es mes o trimestre, se
    compara el mismo periodo entre años («T1: +7,2 % de 2025 a 2026»).
  - Las ventas sin sucursal asignada cuentan en el total, pero no en esas comparaciones.
  - Un periodo con ventas en menos del 90 % de sus días (`dias_con_ventas` del Core API) se marca «(parcial)» y tampoco
    entra en ellas: 2026 hasta septiembre, 2022 sin noviembre ni diciembre y febrero de 2023 con un solo día.
  - El resultado también trae `historia_desde`, desde cuándo hay datos.
- **Gráfica:** el tiempo con otra dimensión va en barras agrupadas, o en líneas si son más de 12 meses; una serie en el tiempo,
  en barras o líneas; una dimensión que no es tiempo, en barras horizontales. Lleva todas las filas; la tabla, hasta 24.
- **Búsqueda tolerante:** el contexto pide `tolerante=true` a `/api/consulta/productos`. Si el Core API corrige un nombre
  («arrox» por «arroz»), el resultado trae `busqueda_corregida` y el modelo lo dice.
- **Bucle y verificador:**
  - una llamada escrita como texto se reconoce también sin la etiqueta de apertura o como JSON solo;
  - en la última ronda nunca se muestra: va la respuesta de respaldo;
  - el verificador pide corregir «no hay datos de años anteriores», o un comienzo posterior («hay datos desde 2024»), cuando
    la herramienta informó datos desde antes.
- **Rankings:** `productos_mas_vendidos` solo ordena productos; las sucursales y las categorías van en `historial_ventas` con
  `por`.
- **Histórico de un producto:** con el catálogo del análisis, ni el prompt ni la descripción logran que el modelo agrupe por
  año («histórico de ventas de …» salía por quincenas). Por eso el despliegue enciende la mejora P6 de INV-33
  (`MEJORAS=agrupacion,reordenar` en los dos compose, en k8s y en `.env.example`; `reordenar` es la búsqueda de la guía
  adoptada el 2-dic, ver «Conocimiento»): si la pregunta dice «histórico», «por año» o
  «años» y la llamada no trae agrupación, días, `por` ni `anios`, agrupa por año. El valor por defecto del código sigue
  siendo `ninguna`.
- **Respaldo:** si el borrador no pasa la verificación, la respuesta de respaldo empieza con las conclusiones del análisis,
  calculadas por el código, antes de las primeras filas de cada tabla.
- **Totales omitidos:** el verificador no pide decir cuántas filas hay en un resultado del análisis: sus conclusiones cubren
  todas y la tabla del chat ya lo dice.
- **Evaluación:** el conjunto `inv82` (15 preguntas) y su confirmación `inv82-b` (8, a ciegas) guardan los hechos fuera del
  repositorio (`INVENTAIO_HECHOS_DIR`). En el v1 y los holdouts, `por` con un periodo vale donde se esperaba `agrupacion` con
  ese periodo (equivalencia 4 de `evaluacion/equivalencias.py`).

## Pruebas

```bash
cd nlp_agent
~/venvs/inventaio/bin/python -m pytest -m "not llm and not bedrock" --cov=.   # como el CI: Ollama y Bedrock simulados
~/venvs/inventaio/bin/python -m pytest -m llm                                  # con Ollama y el modelo reales (solo local)
AWS_PROFILE=inventaio-spike ~/venvs/inventaio/bin/python -m pytest -m bedrock   # con Bedrock real (solo local)
```

- Las unitarias usan un Ollama simulado (`httpx.MockTransport`, en `tests/conftest.py`). Cubren:
  - la forma de la llamada con herramientas (contrato con la API nativa);
  - las respuestas normales y en stream;
  - los argumentos que llegan como texto JSON;
  - el razonamiento filtrado;
  - cada código de error y el tiempo máximo;
  - los eventos SSE;
  - que el texto no llegue a los registros;
  - que no haya credenciales.
- La marca `llm` prueba `/ready` y el «hola» de punta a punta con el modelo real. Se salta sola si Ollama no responde.
- `ClienteBedrock` se prueba contra un Bedrock simulado (`tests/bedrock_falso.py`): forma y firma de la petición, traducción de mensajes, streaming con llamadas por partes, errores, reintentos y el arnés con `--proveedor bedrock`. La marca `bedrock` (`tests/test_bedrock_real.py`) es la sonda con el modelo real; se salta sin credenciales.
- Umbral de cobertura: 90 % (`nlp_agent/.coveragerc`).

## Seguridad

- Solo lectura: el agente no escribe en ninguna parte y no tiene acceso a la base de datos.
- Ni el 8002 ni el 11434 se publican, y Ollama nativo escucha solo en `127.0.0.1`.
- Sin credenciales propias ni secretos en el código.
- Sin el texto de los mensajes en los registros.
- `OLLAMA_NO_CLOUD=1`: ningún modelo de Ollama corre fuera del equipo. Con `LLM_PROVEEDOR=bedrock` el modelo corre en Amazon Bedrock, dentro de la cuenta de AWS (D26), y las credenciales salen de la cadena estándar de AWS, nunca del código.
