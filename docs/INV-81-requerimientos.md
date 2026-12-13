# INV-81 · Temporada en el pronóstico: productos estacionales sin ventas recientes · Requerimientos

| Campo | Valor |
| --- | --- |
| Jira | INV-81 «Temporada en el pronóstico: productos estacionales sin ventas recientes» · Sprint 9 · límite: 18-dic |
| Depende de | INV-63 (holdout 2026 y exploración, con su código), INV-62 (receta del reentrenamiento y pronóstico al día presente), INV-73 (calibración por estrato) e INV-75 (bodega de evaluación) |
| Rama | `feature/INV-81-temporada`, desde `develop` (`83db033`) |
| Protocolo | `notebooks/preregistro_temporada_2026.json`, se registra antes de estimar o entrenar nada |

Revisión del 13 de diciembre de 2026 contra `develop`, la bodega local (ventas hasta el 30-sep-2026) y la bodega de evaluación de
INV-75. Las decisiones del usuario salen de los formularios de ese día; las marcadas como «propuesta» son técnicas y quedan a su
aprobación junto con este documento.

## Términos

| Término | Qué significa aquí |
| --- | --- |
| Producto estacional | Vende más de la mitad de sus unidades del año en dos meses seguidos y repite esa temporada en al menos dos años (2023 a 2025) |
| Temporada navideña | De noviembre a la primera quincena de enero. Hay tres con datos: 2023, 2024 y 2025 |
| Venta del año anterior | Lo que vendió el par (producto y sucursal) en las mismas fechas de la ventana un año antes (364 días, para conservar el día de la semana) |
| Piso estacional | Para un producto estacional, el pronóstico no baja de la venta del año anterior multiplicada por un factor |
| Receta vigente reentrenada | El mismo modelo y las mismas variables de hoy, entrenados con los mismos datos que el candidato |
| Desfase | Días hábiles entre las últimas ventas cargadas y la fecha desde la que se pronostica (hoy, 74) |
| Costo | 0,25 por unidad faltante y 0,03 por unidad sobrante de la cantidad de reposición. Es la métrica de negocio |

## 1. Historia de Jira

Como usuario del negocio, quiero que el pronóstico de diciembre y de otras temporadas tenga en cuenta lo que se vendió en las mismas
fechas de años anteriores, para no quedarme sin productos de temporada que hoy no se venden. Criterios: (1) medir cuántos productos
son estacionales y cuánto pesan; (2) cada camino se evalúa con su regla registrada antes de correr, y entra al reentrenamiento si
cumple; (3) se revisa el ejemplo de diciembre; (4) la confirmación con las ventas de nov-2026 a ene-2027 queda registrada antes de
cargarlas; (5, deseable) se despliega en staging. Además, la tarea 7: reestimar el ajuste por estrato de la rama intermitente, empezando
por la cabeza que la calibración de INV-73 dejó fuera en septiembre de 2026.

## 2. Hallazgos al contrastar con lo construido

| Hallazgo (13-dic) | Consecuencia |
| --- | --- |
| **El pronóstico ya parte de hoy** desde INV-62: la ventana son los 15 días hábiles que siguen a la fecha de la consulta (hoy, o la que se pida). Lo que se quedó en el 30-sep son las ventas cargadas: hoy hay 74 días hábiles sin datos, y las variables del modelo miran las ventas hasta esa fecha | Un producto navideño pronosticado hoy sale en 0: a finales de septiembre no se vendía. Vera cierra con «Datos al 30 de septiembre de 2026», que se lee como si el pronóstico fuera de esa fecha |
| **Aun con las ventas al día, el modelo no ve la temporada.** Con los datos al 13-dic-2025, para el 14 al 28-dic-2025 pronosticaba en tres galletas navideñas el 7 %, el 14 % y el 25 % de lo vendido; la venta de las mismas fechas de 2024 fue el 105 %, el 121 % y el 199 % | La venta del año anterior predice mucho mejor que el modelo en estos productos |
| **Productos estacionales:** con la regla de los términos son 135 de 3460 con al menos 30 unidades en 2023-2025; 114 son navideños (temporada de noviembre a enero). Pesan el 1,3 % de las unidades del año y el 3,7 % del valor, pero el 8 % de las unidades de diciembre | Cumple la medición del criterio 1 |
| **Solo una parte entra al modelo:** en las ventanas de la temporada, la matriz de evaluación tiene 43 productos estacionales en 2023, 64 en 2024 y 88 en 2025. El resto no cumple la historia mínima (días con venta) y el servicio responde que no hay historia suficiente | Los caminos mejoran a los que tienen pronóstico; los demás quedan fuera de alcance (riesgo anotado) |
| **No hay ventas de noviembre y diciembre de 2022** en ninguna sucursal: la bodega salta del 31-oct-2022 al 2-ene-2023 | La temporada de 2023 no tiene año anterior. Solo se pueden evaluar 2024 y 2025 |
| **La función de la exploración de INV-63 cuenta ese hueco como cero** (`venta_anio_anterior`): en la temporada de 2023 dice que el año anterior no se vendió nada (193 filas de estacionales en cero, ninguna sin dato) | Se corrige: una ventana del año anterior que cae en días sin datos del negocio es «sin dato», no cero |
| **Evidencia previa.** Las variables de calendario de INV-62 mejoraron el costo en 2024-25 (+3,3 %) y 2025-26 (+6,8 %), pero no en 2023-24, y no entraron por la regla (decisión 45). La exploración de INV-63 probó la venta del año anterior junto con la temporada: la ganancia se concentró de noviembre a febrero y no se confirmó de mayo a septiembre, donde no hay temporada. En INV-75, la única ganancia fue en enero y febrero | Esta vez la búsqueda y la confirmación se hacen en temporadas, que es donde el efecto existe |
| **La cabeza de la rama intermitente** cubre 0,83 en septiembre de 2026, frente al objetivo de 0,893 (INV-73). El ajuste por estrato vive en el paquete (`offset_relativo_por_estrato`) | Tarea 7: se reestima sin tocar el modelo |

## 3. Decisiones

| Decisión | Detalle | Quién |
| --- | --- | --- |
| Regla de estacional | Más de la mitad de las unidades del año en dos meses seguidos y repite en al menos dos años | Usuario, 13-dic |
| Caminos | La venta del año anterior como variable del modelo, y el piso estacional. El calendario solo para estacionales queda fuera | Usuario, 13-dic |
| Escenarios | Con las ventas al día (se elige con este) y con un desfase como el de hoy (se reporta) | Usuario, 13-dic |
| Mensaje | «Pronóstico de los 15 días hábiles desde el 13 de diciembre (14 al 28 de diciembre). Ventas cargadas hasta el 30 de septiembre de 2026.» La fecha cambia con la de la consulta | Usuario, 13-dic |
| Búsqueda y confirmación | Se elige con la temporada 2024 y se confirma una sola vez con la de 2025. La de 2023 no se evalúa (no tiene año anterior) | Propuesta |
| Candidatos | Además de cada camino solo, los dos juntos (el piso sobre el modelo con la variable) | Propuesta |
| El piso también en la demanda esperada | El piso sube la cantidad de reposición y también la mediana que muestran Predicciones y Vera; si no, Vera diría «0 unidades» con una reposición de cientos | Propuesta |
| Factor del piso | Se elige en la temporada de búsqueda entre 0,5, 0,75 y 1, multiplicado por el crecimiento del negocio (venta total de los 60 días hábiles hasta el último dato frente a los mismos días un año antes) | Propuesta |
| Tarea 7 | El ajuste por estrato de la rama intermitente se reestima con los orígenes de enero a junio de 2026 y se evalúa con los de julio a septiembre | Propuesta |

## 4. Diseño

### 4.1 Candidatos

| Id | Qué es | Toca el modelo |
| --- | --- | --- |
| P0 | La receta vigente reentrenada (14 variables, LightGBM cuantílico relativo, calibración por estrato) | — |
| V | P0 más la venta del año anterior en la ventana, dividida por la base del modelo (la misma que divide al objetivo), sin dato cuando cae en días sin ventas del negocio | Sí: un paquete nuevo |
| F | P0 con el piso estacional: en los productos estacionales, la mediana y la cantidad de reposición no bajan de factor × crecimiento × venta del año anterior | No: se aplica después del modelo |
| VF | V con el piso estacional | Sí |

### 4.2 Cómo se corre

Un orquestador por etapas, `notebooks/21_temporada.py`, como el de INV-75, sobre la bodega de evaluación de INV-75
(`data/processed_real/evaluacion_inv75`, que pasa la compuerta de la serie). Cada etapa queda en MLflow, experimento
`EDA-fix-nivel1-21-temporada-2026`.

1. **Preregistro:** el protocolo en git y en MLflow, antes de todo.
2. **Estacionales:** la lista con la regla, calculada solo con las ventas hasta el inicio de cada temporada evaluada (para la de 2024,
   con 2023; para la de 2025, con 2023 y 2024), así que no mira el futuro. Se guarda con su peso.
3. **Matriz:** la de la exploración, con la venta del año anterior corregida (sin dato en el hueco de 2022).
4. **Búsqueda (temporada 2024, orígenes del 1-nov-2024 al 15-ene-2025):** P0, V, F y VF entrenados con las filas cuya ventana termina
   antes del primer origen (purge). El factor del piso se elige aquí.
5. **Confirmación (temporada 2025, orígenes del 1-nov-2025 al 15-ene-2026), una sola vez,** solo si la búsqueda elige un candidato.
6. **Escenario con desfase (se reporta):** para cada temporada, las variables con las ventas hasta el último día hábil de septiembre y
   la ventana en cada origen de la temporada, como el pronóstico de hoy.
7. **Ejemplo de diciembre:** las tres galletas navideñas del hallazgo, con los datos al 30-sep-2026 y la ventana del 14 al 28-dic-2026.
8. **Tarea 7:** el ajuste por estrato reestimado sobre el modelo del paquete congelado.

### 4.3 Regla de selección (búsqueda)

Sobre las filas de la temporada 2024, se elige el candidato de menor costo en los estacionales que:

- (a) mejora el costo de los estacionales frente a P0, con intervalo del 95 % por encima de 0 (bootstrap de productos, 2000
  repeticiones, semilla 0);
- (b) no empeora el costo del resto del catálogo en las mismas ventanas (el extremo alto del intervalo de la mejora es 0 o más);
- (c) deja la cobertura de la rama intermitente a 0,05 o menos de 0,893.

Si ninguno cumple, no se adopta nada y no se corre la confirmación.

### 4.4 Confirmación (temporada 2025)

| Regla | Qué | Criterio |
| --- | --- | --- |
| E1 | Costo de los estacionales frente a P0 | Mejora con intervalo del 95 % por encima de 0 |
| E2 | Costo del resto del catálogo | No empeora: extremo alto de la mejora de 0 o más |
| E3 | Calibración | Cobertura de la rama intermitente a 0,05 o menos de 0,893 |

Si las tres se cumplen, el candidato entra al reentrenamiento y al servicio. Los orígenes de la temporada 2025 ya los usaron las
exploraciones de INV-63 e INV-75 (no son vírgenes), y se declara en el preregistro. La confirmación con la temporada 2026 (nov-2026 a
ene-2027) queda registrada para cuando se carguen sus ventas.

### 4.5 Tarea 7: el ajuste por estrato

Sobre el modelo del paquete congelado, sin reentrenarlo: el ajuste conformal de cada estrato de la rama intermitente se reestima con los
orígenes de enero a junio de 2026 y se evalúa con los de julio a septiembre. Entra si deja la cabeza a 0,05 o menos de 0,893 y no
empeora el costo de la rama (extremo alto de la mejora de 0 o más). Si entra, cambia el paquete (sus huellas) y va con el lote.

### 4.6 Mensaje del pronóstico

- **Vera:** cuando la respuesta trae un pronóstico con días sin datos, el cierre fijo deja de ser «Datos al 30 de septiembre de 2026» y
  pasa a «Pronóstico de los 15 días hábiles desde el 13 de diciembre (14 al 28 de diciembre). Ventas cargadas hasta el 30 de
  septiembre de 2026.», con las fechas de la consulta. Sin días sin datos, el cierre no cambia.
- **Predicciones:** la línea bajo el gráfico pasa de «Features al … · Pronóstico desde el …» a «Pronóstico de los 15 días hábiles
  desde el … (… al …) · Ventas cargadas hasta el …».
- El pie del chat («Datos al … · Respondió en …») no cambia: vale para todas las respuestas.
- Se hace aunque ningún camino entre.

### 4.7 Si un candidato entra

- **F (sin paquete nuevo):** el servicio de predicción calcula la venta del año anterior del par en la ventana desde la bodega y aplica
  el piso a los productos de la lista de estacionales, que viaja en `models/` con sus huellas. Llega a producción con el lote.
- **V o VF (paquete nuevo):** la variable entra a la receta del reentrenamiento (`FEATURES_EXTRA` de INV-62) y a `features.py`, con
  la prueba de paridad. El paquete nuevo solo llega a producción si supera al congelado con la regla de promoción de INV-62.
- Vera mantiene su aviso de temporada (decisión 47).

## 5. Criterios de aceptación

| Criterio | Cómo se cumple |
| --- | --- |
| 1, cuántos son y cuánto pesan | Hallazgos de la sección 2 y la etapa de estacionales, con su peso en volumen, valor y costo |
| 2, cada camino con su regla registrada | El preregistro y las reglas de 4.3 y 4.4 |
| 3, el ejemplo de diciembre | La etapa 7, con el elegido o con la explicación |
| 4, confirmación con nov-2026 a ene-2027 registrada | En el preregistro, antes de cargar esas ventas |
| 5 (deseable), staging | Pasa al lote del Sprint 9: la fecha del 11-dic ya pasó |
| Tarea 7 | Sección 4.5 |

## 6. Casos de prueba

| Caso | Entrada | Resultado esperado | Tipo |
| --- | --- | --- | --- |
| Regla de estacional | Series sintéticas con y sin temporada, y con una sola temporada | Solo marca las que repiten | Unitaria |
| Sin mirar el futuro | La lista para la temporada 2024 | Solo usa ventas anteriores al 1-nov-2024 | Unitaria |
| Hueco del año anterior | Una ventana cuyo año anterior cae en nov-dic de 2022 | Sin dato, no cero | Unitaria |
| Piso | Un estacional con pronóstico bajo y venta del año anterior alta | La mediana y la reposición suben al piso; un no estacional no cambia | Unitaria (`ml_service`) |
| Paridad | La venta del año anterior en el servicio frente a la matriz | Idénticas | Integración |
| Mensaje de Vera | Un pronóstico con días sin datos y otro sin ellos | El cierre nuevo y el de siempre | Unitaria (`nlp_agent`) |
| Mensaje de Predicciones | Una predicción con desfase | La línea con el periodo y las ventas cargadas | Unitaria (web) |
| Sin regresión | El resto del catálogo en la temporada | El costo no empeora con intervalo por debajo de 0 | Evaluación |
| Ajuste de la cabeza | Julio a septiembre de 2026 | La cabeza a 0,05 o menos de 0,893, o el motivo documentado | Evaluación |

## 7. Plan

| Día | Qué |
| --- | --- |
| Lunes 14 | Aprobación de este documento; preregistro; estacionales y matriz |
| Martes 15 | Búsqueda y, si hay elegido, confirmación |
| Miércoles 16 | Escenario con desfase, ejemplo de diciembre y tarea 7 |
| Jueves 17 | Mensaje en Vera y Predicciones; integración del elegido |
| Viernes 18 | PR, decisión en Confluence y cierre en Jira |

## 8. Riesgos

| Riesgo | Mitigación |
| --- | --- |
| Pocos productos estacionales en la evaluación (64 en la búsqueda, 88 en la confirmación): intervalos anchos | Se declara; el bootstrap es por producto y el resultado se reporta completo |
| La temporada 2025 ya la usaron otras exploraciones | Se declara en el preregistro; ningún candidato se elige con ella |
| Un paquete nuevo (V o VF) no supera al congelado con la regla de promoción de INV-62, que mira los últimos orígenes, sin temporada | F no necesita paquete nuevo; si entra V, se documenta qué llega a producción |
| Los estacionales sin historia suficiente siguen sin pronóstico | Queda anotado; un pronóstico para ellos con la venta del año anterior sería otra historia |
| No hay ventas de la temporada 2026 | La confirmación con ellas queda registrada para cuando se carguen |
