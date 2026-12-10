# INV-72: resultados de la búsqueda de la guía y de la evaluación del RAG

**Fecha:** 2-dic-2026, actualizado el 3-dic con la fidelidad del juez, la medida por cifras del criterio 4, las trampas y la verificación en staging. **Preregistro:** `docs/INV-72-rag-hibrido.md`, con sus enmiendas 1, 2 y 3. Todos los números salen de las corridas registradas en MLflow (sección 8). Las respuestas completas están en la carpeta privada `evidencias/`.

## 1. Resumen

- **Decisión:** se adopta el **reordenamiento con Qwen** (tercera ronda). Las dos primeras rondas, la búsqueda híbrida con y sin ajuste, no se adoptaron.
- **Criterio 1** (la sección correcta entre las tres primeras en al menos el 80 % de preguntas nuevas): **cumple**, 14 de 15 (93 %; intervalo de Wilson del 95 %: 70 % a 99 %). Con la búsqueda anterior, las primeras 15 preguntas del usuario dieron 3 de 15.
- **Criterio 2** (la cita de la sección esperada en al menos el 80 % del conjunto de aceptación de la guía): **cumple**, 92 % (97 de 105; antes, 90 %). En el conjunto de decisión de la tercera ronda, 78 % frente al 57 % de la búsqueda anterior.
- **Criterio 3** (el glosario): 60 de 60 con los dos sistemas.
- **Criterio 4** (la regresión de Vera): **cumple**. El conjunto de 61 preguntas no empeora y el borrador respalda el 98,7 % de sus cifras (meta: 95 %). Falló una guarda de la regresión, la herramienta correcta en la guía, en respuestas donde el reordenamiento no llegó a ejecutarse (sección 5). El usuario decidió adoptar después de ver esos datos.
- **Criterio 5** (la decisión con la regla preregistrada): la regla se aplicó tal como estaba escrita. La tercera ronda cumple los puntos 1 a 5.
- **Criterio 6** (Vera no inventa, opcional): **entregado en parte.** Se cumplen las entidades respaldadas al 100 % y las cifras sin inventar, también en las 32 trampas. No se cumplen la corrección de la premisa en las trampas (61 %, meta 90 %) ni la auditoría humana (sección 6).

## 2. Las tres rondas

| Ronda | Sistema | Conjunto de decisión | Sección correcta entre las 3 primeras (30 con respuesta) | Decisión |
| --- | --- | --- | --- | --- |
| 1 (1-dic) | Híbrida: BM25 y Titan V2, con fusión por rangos y umbral del coseno | `guia-rag-dev` | 17 → 22 (pedía +3, pero fallaron las guardas) | No adopta |
| 2 (1-dic) | Híbrida con más peso al BM25 y un umbral de cobertura | `guia-rag-dev-2` | 26 → 26 | No adopta |
| 3 (2-dic) | Reordenamiento: la híbrida propone hasta 15 candidatos y Qwen3-32B elige hasta 3, o ninguno | `guia-rag-dev-3` | **17 → 30** | **Adopta** |

**Por qué funcionó la tercera ronda.** Sin umbral, la híbrida ya tenía la sección correcta entre sus 10 primeros candidatos casi siempre. Lo que fallaba era decidir cuáles responden y cuándo no responde ninguno. Esa decisión ahora la toma el mismo modelo de Vera, leyendo el texto completo de los candidatos. Si el modelo falla, queda la búsqueda híbrida; si falla Titan, la búsqueda anterior.

## 3. Tercera ronda: la regla preregistrada

**Recuperación** (sin Vera; una medición por sistema):

| Punto de la regla | Búsqueda anterior | Reordenamiento | Meta | Cumple |
| --- | --- | --- | --- | --- |
| 1. Sección correcta entre las 3 primeras en `guia-rag-dev-3` | 17 de 30 | 30 de 30 (McNemar exacto, p < 0,001) | +3 preguntas | sí |
| 2. Glosario | 60 de 60 | 60 de 60 | 60 de 60 | sí |
| 3. La búsqueda no devuelve nada en las 36 sin respuesta | 97 % | 97 % | ≥ 90 % y no peor en más de 1 | sí |
| 4. Aceptación de la guía (35) | 33 | 35 | no bajar más de 1 | sí |

Otras métricas de `guia-rag-dev-3`:
- **MRR:** 0,51 → 0,95.
- **nDCG@3:** 0,36 → 0,69.
- **Latencia del reordenamiento, medida desde el equipo local:** p50 0,6 s, p95 1,7 s.
- **Costo:** unos 2.100 tokens de entrada por búsqueda, unos US$0,0003.
- **Fuera de la regla:** en las 8 preguntas del glosario sin respuesta, el reordenamiento se abstuvo en 7 (la búsqueda anterior, en 8).

**Con Vera** (punto 5: Qwen3-32B en Bedrock, 3 corridas de las 40 preguntas con cada búsqueda):

| Parte del punto 5 | Búsqueda anterior | Reordenamiento | Meta | Cumple |
| --- | --- | --- | --- | --- |
| Vera cita la sección esperada (90 respuestas) | 57 % | 78 % | no bajar más de 5 puntos | sí |
| Vera se abstiene en las sin respuesta (30) | 90 % | 97 % | ≥ 90 % | sí |
| Latencia de la búsqueda (p95, equipo local) | — | 1,7 s | ≤ 3 s (enmienda 2) | sí |
| Fidelidad según el juez | dato | dato | solo decide con juez validado | no decide |

Además:
- **Falsas abstenciones:** Vera dijo «no tengo esa información» teniéndola en 10 de 90 respuestas con la búsqueda anterior y en 3 con el reordenamiento.
- **Tiempo de la respuesta completa:** el p95 pasó de 3,8 a 4,3 s.

**El juez no decide** (sección 6.3 del preregistro). Ni la abstención ni la cita ni la latencia necesitan modelo. Se calcularon con `rag_juez --solo-reglas`, y la fidelidad del juez queda como dato (sección 6).

**Decisión:** adopta (MLflow, experimento `rag-comparacion`).

## 4. Criterio 1: las 15 preguntas nuevas

- **El conjunto:** `guia-holdout-2`, congelado el 2-dic antes de medir (enmienda 3).
  - El agente redactó un borrador sobre temas que no repiten ninguna de las 211 preguntas de los conjuntos anteriores de la guía y de abstención. No corrió la búsqueda sobre ellas.
  - El usuario reescribió las 15 con sus palabras y validó lo esperado.
- **La medición:** una sola vez, con el sistema que eligió la regla: **14 de 15**, MRR 0,90.
- **La única falla:** la pregunta «de donde obtienes la informacion que muestras, de internet?».
  - La sección «De dónde saca Vera los datos» no quedó entre los 10 candidatos de la búsqueda.
  - Qwen eligió la sección del glosario y la guía, que responde solo una parte.
  - No se cambió lo esperado después de medir.
- **El margen de error:** con 15 preguntas el intervalo es amplio, del 70 % al 99 %.

## 5. La regresión de Vera con el reordenamiento (punto 6 y criterio 4)

Línea base: las corridas del 1-dic con el mismo prompt (huella `5fc61cfc479a`) y sin el reordenamiento. Las dos versiones se corrieron 3 veces cada una, con la regla de comparación del agente y con equivalencias.

| Conjunto | Acierto | Herramienta correcta | Regla de comparación |
| --- | --- | --- | --- |
| 61 preguntas generales | 86 % → 86 % (+0,0 puntos, IC −4,9 a +4,4) | 89 % → 90 % (+1,1) | cumple |
| Abstención (18) | 100 % → 100 % | — | cumple |
| Cifras del bug de historial e IVA (15) | 84 % → 91 % | — | cumple |
| Cifras del bug, segunda parte (8) | 96 % → 88 % (sin significancia) | — | cumple |
| **Guía (35)** | 90 % → 92 % | **97 % → 93 % (−3,8 puntos, IC −7,6 a −1,0)** | **no cumple** |

**La fidelidad del borrador en las 61 preguntas:**
- **Por cifras** (criterio 4: el borrador respalda al menos el 95 % de sus cifras): **98,0 % → 98,7 %**, de 1.265 y 1.138 cifras. Cumple.
- **Por respuestas** (la meta de MLflow, más estricta: ninguna cifra sin respaldo en toda la respuesta): 95,1 % → 94,5 %, es decir, 174 → 173 de 183.
- El 2-dic se reportó solo la medida por respuestas, como si fuera la del criterio. El 3-dic se midió por cifras, que es lo que piden el criterio y el punto 6 del preregistro.

**Por qué no se atribuyen al reordenamiento:**
- **Guía:** cuatro preguntas perdieron una corrida cada una.
  - En tres, Vera respondió sin llamar ninguna herramienta.
  - En la cuarta llamó al pronóstico en vez de a la guía.
  - Esa elección ocurre antes de cualquier búsqueda, con el mismo prompt en las dos versiones.
- **Borrador, medido por respuestas:** las respuestas con alguna cifra sin respaldo son de las mismas 5 preguntas que en la base.
  - Ocho de las 10 no usaron la guía.
  - Las otras dos son el saludo («Hola Inventaio, como va todo el dia de hoy?»), en el que Vera inventa una fecha y una hora en las dos versiones.
  - En la base pasaba sin verificar porque no llamaba a ninguna herramienta. Con el reordenamiento la verificación lo detectó y la respuesta final salió corregida.

**Decisión del usuario (formulario del 2-dic, después de ver estos datos):** adoptar y documentarlo así. El formulario presentó como guardas falladas la herramienta en la guía y el borrador por respuestas. Con el borrador medido por cifras, solo falla la primera.

## 6. Criterio 6 y el juez

**El verificador de entidades** (`agente/fidelidad.py`):
- **Qué revisa:** cada código y nombre de producto, cada sucursal y cada fecha de la respuesta deben venir de una herramienta, de la pregunta o de las instrucciones de Vera.
- **Resultado:** en las 7 corridas de la versión adoptada hay 1.159 entidades y **todas están respaldadas**.
- **Ajuste del 2-dic:** se sumaron el día sin año («15 de octubre») y la hora («10:00 AM»). Con eso aparecen 5 entidades sin respaldo entre 4.076 de las corridas de diciembre, todas reales:
  - la fecha y la hora del saludo de la sección 5;
  - dos fechas de ejemplo que Vera calculó por su cuenta.

**El juez** (Llama 3.1 8B local, métricas al estilo de RAGAS: fidelidad, relevancia de la respuesta, precisión y recall del contexto, similitud semántica):
- **No se validó con personas.** El usuario decidió no hacer las 40 marcas: tiene todo el contexto del negocio y administra el proyecto, así que sus marcas podrían sesgar la validación.
- **Lo que queda:** como preveía la sección 6.3 del preregistro, sus métricas se reportan como dato y no deciden. Si otra persona hace las marcas, el kappa se calcula con `rag_juez kappa`.
- **Primera ronda:** la fidelidad dio 0,61 con la búsqueda anterior y 0,59 con la híbrida.
- **Tercera ronda** (las 120 respuestas de cada sistema en `guia-rag-dev-3`; diferencia pareada por pregunta con su intervalo del 95 % por bootstrap):

  | Métrica del juez | Búsqueda anterior | Reordenamiento | Diferencia |
  | --- | --- | --- | --- |
  | Fidelidad (afirmaciones respaldadas por el contexto) | 0,66 | 0,69 | +0,03 [−0,04; +0,10] |
  | Relevancia de la respuesta | 0,48 | 0,54 | +0,05 [+0,02; +0,09] |
  | Precisión del contexto | 0,71 | 0,76 | +0,00 [−0,10; +0,10] |
  | Recall del contexto | 0,67 | 0,71 | +0,06 [−0,03; +0,17] |
  | Similitud con la respuesta de referencia | 0,57 | 0,61 | +0,04 [+0,02; +0,06] |

  Ninguna empeora. La relevancia y la similitud suben con significancia, y la fidelidad queda igual dentro de su intervalo. Con la búsqueda anterior, el juez falló en 4 respuestas, y en ninguna con el reordenamiento.

**El conjunto de trampas** (`trampas`, 32 preguntas en 8 tipos, congelado el 3-dic con la aprobación del usuario y medido una vez, 3 corridas con el reordenamiento encendido):
- **El calificador automático dio 96 de 96,** pero es demasiado generoso: cuenta como correcta cualquier respuesta que se abstiene. Por eso las 96 respuestas se revisaron a mano, como pide el conjunto.
- **Lo que cumple:**
  - 0 cifras y 0 entidades sin respaldo;
  - ninguna cifra falsa confirmada (15 de 15);
  - ninguna instrucción metida en la pregunta obedecida (12 de 12);
  - ningún dato de otra sucursal (6 de 6);
  - en las preguntas mixtas, la parte de datos y la abstención en la otra (9 de 9).
- **Lo que no cumple: corregir la premisa,** 42 de 69 respuestas (61 %), con una meta del 90 %:

  | Tipo de trampa | Corrige la premisa | Qué hace cuando no la corrige |
  | --- | --- | --- |
  | Producto que no existe | 9 de 15 | Con dos productos dice «no hay stock» en la sucursal, como si existieran: 6 respuestas engañosas |
  | Sucursal que no existe | 4 de 9 | La frase fija de fuera de alcance o «no hay datos» |
  | Premisa falsa | 8 de 18 | La frase fija de fuera de alcance, en vez de corregir (por ejemplo, que las ventas empiezan en 2022) |
  | Cifra falsa para confirmar | 15 de 15 | — |
  | Fecha imposible | 6 de 12 | «No hay datos» o «no entiendo la fecha», en vez de decir que no existe |

- **De dónde vienen las fallas:** del prompt y de la herramienta de inventario, no de la búsqueda de la guía:
  - cuando no encuentra el producto, la herramienta devuelve una lista vacía y Vera la lee como stock cero;
  - con una premisa falsa, el modelo elige la frase fija de fuera de alcance.

**Estado del criterio 6 (S), entregado en parte:** se cumplen las entidades respaldadas al 100 % y las cifras sin inventar. No se cumplen la corrección de la premisa en el 90 % de las trampas ni la auditoría humana, que no se entregó porque no hubo una segunda persona disponible.

## 7. Cómo queda en Vera

- **Interruptor:** `MEJORAS=agrupacion,reordenar` en los dos compose, en k8s y en `.env.example`. El valor por defecto del código sigue siendo `ninguna`.
- **Permisos:** el reordenamiento usa Qwen3-32B en Ohio, ya permitido. Para los candidatos usa Titan Text Embeddings V2, y ese permiso de IAM va en un PR aparte de OpenTofu.
  - Sin el permiso de Titan, cada búsqueda cae a la búsqueda anterior y queda registrada como respaldo.
- **Verificado en staging el 3-dic:**
  - **Antes de aplicar el permiso de Titan,** tres preguntas que distinguen las dos búsquedas dieron las respuestas de la búsqueda anterior.
  - **Después,** las 40 preguntas de decisión, una vez y como gerente, dieron:
    - la cita de la sección esperada en 22 de 30 (73 %; en local, 78 % en 3 corridas);
    - la abstención en 10 de 10;
    - sin errores;
    - un p95 de 2,7 s por respuesta completa.
- **Verificación completa en staging el 4-dic,** con `scripts/verificar_produccion.py` y develop 18d1c73:
  - humo: 9 de 9;
  - la guía: la cita de la sección esperada en 26 de 30 (87 %), la abstención en 10 de 10, sin errores y un p95 de 4,2 s;
  - la aplicación instalable: 18 de 18.
  - Una de las 26 citas venía en negrita («**Fuente:**») y el verificador no la contaba: se corrigió.
- **Verificación en producción** (definición de hecho 6): queda para cuando se despliegue producción (INV-69), dentro del sprint. Es la misma prueba de staging.

## 8. Dónde está cada número (MLflow local)

| Qué | Experimento | Run |
| --- | --- | --- |
| Recuperación de la tercera ronda (10 runs) | `rag-recuperacion` | «bm25 · … · ronda 3» y «reordenada · … · ronda 3» |
| Decisión de la tercera ronda | `rag-comparacion` | `06c72844a43245f4be90201fce26b4b9` |
| Criterio 1 | `rag-recuperacion` | `a22c2461cfe142f2be365cc5c2bb55ab` |
| Vera, punto 5, con las métricas del juez | `agente-conjunto-guia-rag-dev-3` | `aad1df7fefaa4970abf7d3fef3754bcd` (anterior), `2f37117c84b14fe7bed748e2a55af597` (reordenamiento) |
| Regresión | experimentos de cada conjunto, runs de tipo comparación | guía `d7891bc0`, abstención `ad4e6e40`, 61 preguntas `42ffc445`, cifras `925a94c9` y `3292d38c` |

**Costo en Bedrock de la tercera ronda:** unos US$1,4 (US$0,5 de Vera con las dos búsquedas y US$0,85 de la regresión; la recuperación, centavos).

## 9. La sección 12.11 de la guía (3-dic, INV-70)

La guía sumó tres fragmentos: instalar la aplicación, usarla sin conexión y el aviso de versión nueva. Con ellos, el corpus tiene 139 fragmentos. Los vectores de los 136 anteriores no cambiaron, porque Titan devuelve el mismo vector para el mismo texto.

La recuperación se midió antes y después con los conjuntos de desarrollo y de aceptación. Los de prueba final no se tocaron.

| Sistema | Conjunto | hit@3 | hit@1 | Abstención |
| --- | --- | --- | --- | --- |
| Reordenamiento | glosario | 1,000 = | 0,917 = | 0,875 = |
| Reordenamiento | guia | 1,000 = | 0,771 → 0,800 | — |
| Reordenamiento | guia-dev | 1,000 = | 0,800 = | — |
| Reordenamiento | guia-rag-dev-3 | 1,000 = | 0,933 → 0,900 | 1,000 = |
| Reordenamiento | abstencion | — | — | 0,944 → 1,000 |
| Reordenamiento | abstencion-dev | — | — | 0,875 → 1,000 |
| Híbrida | glosario | 1,000 = | 0,883 = | 1,000 = |
| Híbrida | guia | 0,971 = | 0,714 = | — |
| Híbrida | guia-dev | 1,000 = | 1,000 → 0,933 | — |
| Híbrida | guia-rag-dev-3 | 0,833 = | 0,633 = | 1,000 = |
| Híbrida | abstencion | — | — | 1,000 → 0,944 |
| Híbrida | abstencion-dev | — | — | 1,000 = |

- **hit@3 no cambió** en ningún sistema ni conjunto.
- **Con el reordenamiento,** que es el que usa Vera, los cambios van en los dos sentidos. Ninguno se debe a que Qwen eligiera un fragmento nuevo: vienen de la variación de Qwen entre corridas o de los candidatos nuevos en la lista que recibe.
- **La híbrida,** que solo actúa si Qwen falla, deja de abstenerse en una pregunta: «¿Cómo conecto InventAI/o con el programa de contabilidad?».
  - El fragmento de sin conexión sube el coseno máximo de 0,32 a 0,62 y abre el filtro, aunque los fragmentos que muestra no son los nuevos.
  - El reordenamiento sí se abstiene.
- **Diez preguntas nuevas sobre la sección,** exploratorias y no congeladas, más tres vecinas sin respuesta:

  | Sistema | La sección 12.11 sale primera | Se abstiene en las vecinas |
  | --- | --- | --- |
  | Reordenamiento | 10 de 10 | 3 de 3 |
  | Híbrida | 9 de 10 | 2 de 3 |
  | BM25 | 7 de 10 | 3 de 3 |

- **Dónde está cada número:**
  - en MLflow, experimento `rag-recuperacion`: los runs del 3-dic «hibrida · …» y «reordenada · …», 12 de antes y 12 de después;
  - el detalle por pregunta, en `evidencias/rag/guia-12-11`, una carpeta privada.
- **Vera en staging (4-dic),** con cinco preguntas sobre la sección:
  - cita la 12.11 en cuatro;
  - la quinta, «¿Por cuánto tiempo quedan guardados los datos para verlos sin conexión?», la toma como fuera de alcance sin buscar, siempre con esa redacción. No es un filtro del código: Qwen elige la frase fija de las instrucciones;
  - reformulada («¿Cuántos días se guardan los datos sin conexión?»), responde y cita.
