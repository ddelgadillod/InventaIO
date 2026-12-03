# guia-holdout-2: la confirmación del criterio 1 en la tercera ronda

**Estado:** borrador del 2-dic-2026. Lo valida y reescribe el usuario. Se congela antes de medir y se mide una sola vez.

## Para qué

Confirma el criterio 1 de INV-72: la búsqueda de la guía debe encontrar la sección correcta entre las tres primeras en al menos el 80 % de las preguntas (hit@3 ≥ 0,8). Se mide con el sistema que elija la regla de la tercera ronda: el reordenamiento si entra, el BM25 si no (`docs/INV-72-rag-hibrido.md`, enmienda 2).

## Cómo se hizo

- **Decisión del usuario (2-dic):** el agente redacta las preguntas y lo que debe hacer Vera; el usuario las valida y las reescribe con sus palabras. Es el mismo proceso del primer holdout.
- **Temas:** 15 secciones de la guía que no repiten ninguna de las preguntas ya usadas en `guia`, `guia-dev`, `guia-holdout`, `guia-rag-dev`, `guia-rag-dev-2` ni `guia-rag-dev-3`.
- **Forma:** como escribe alguien del negocio, sin tildes y con abreviaturas, y dos de «¿es posible…?». Los tres roles: 5 del gerente, 7 de administradores de sucursal y 3 del administrador de bodega.
- **Bloques:** A, cómo hago algo (6); B, por qué sale así (5); C, cómo funciona Vera (4).
- **Sin mirar resultados:** el agente no corrió la búsqueda ni a Vera sobre ellas. La sección esperada sale de la guía.

## Campos

Los mismos de `guia-rag-dev-3`: `seccion_esperada` (cuenta como acierto cualquiera de las listadas entre los tres primeros fragmentos), `respuesta_referencia`, `estilo` y, en `nota`, lo que debe hacer Vera.
