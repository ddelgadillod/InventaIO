# INV-75 · Días de pago en el pronóstico: quincena, prima y primera semana del mes · Requerimientos

| Campo | Valor |
| --- | --- |
| Jira | INV-75 «Variables de quincena, prima y eventos locales en el pronóstico» · 5 puntos de historia · Sprint 9 · límite acordado: 16-dic |
| Depende de | INV-63 (holdout 2026 y exploración preregistrada, con su código) e INV-62 (receta del reentrenamiento programado) |
| Rama | `feature/INV-75-quincenas-primas`, desde `develop` (`83db033`) |
| Protocolo | `notebooks/preregistro_dias_de_pago_2026.json`, registrado antes de estimar o entrenar nada |
| Resultado | No se adopta ningún candidato (13-dic): sección 9 |

Revisión del 13 de diciembre de 2026 contra `develop`, la bodega local (ventas hasta el 30-sep-2026) y la evidencia de INV-63.
Las decisiones del usuario salen del formulario de ese día; las marcadas como «propuesta» son técnicas y quedan a su aprobación
junto con este documento.

## Términos

| Término | Qué significa aquí |
| --- | --- |
| Factor de calendario | La variable `factor_calendario_ventana` del modelo: el promedio, en los 15 días hábiles de la ventana, del producto de los efectos de calendario de cada día (festivos, puentes, Semana Santa, bloques de diciembre y tramos del mes) |
| Tramos del mes | Partes del mes con un efecto propio en la venta: hoy, inicio (días 1 a 3), quincena y fin de mes (día 28 o más) |
| Receta vigente reentrenada | El mismo modelo y las mismas variables de hoy, entrenados con los mismos datos que el candidato: la referencia justa para medir un cambio |
| Paquete congelado | Los modelos que sirve producción hoy, con corte al 31-dic-2025 |
| Búsqueda y confirmación | Se elige el candidato con los orígenes hasta el 3-may-2026 y se confirma una sola vez con los 9 orígenes de mayo a septiembre de 2026, para que elegir y evaluar no usen los mismos datos |
| Costo | Lo que cuesta el límite de negocio del pronóstico: 0,25 por unidad faltante y 0,03 por unidad sobrante. Es la métrica de negocio |

## 1. Historia de Jira

Como gerente, quiero que el pronóstico tenga en cuenta las quincenas, las primas y los eventos locales, para que las compras se
anticipen a los picos de venta. Criterios: (1) variables de quincena y de prima en la ingeniería de variables, sin fuga temporal;
(2) evaluación preregistrada antes de ver los resultados, con walk-forward con purge y el holdout 2026; (3) se adopta solo si la
mejora tiene un intervalo de confianza del 95 % por encima de 0 y no la contradice el último periodo.

## 2. Hallazgos al contrastar con lo construido

| Hallazgo (13-dic) | Consecuencia |
| --- | --- |
| **La ficha dice que el calendario no tiene quincenas ni primas, pero sí las tiene.** `dw.dim_tiempo` marca `es_quincena` (el día 15 y el último del mes) y `es_periodo_prima` (10 a 30 de junio y 1 a 20 de diciembre) desde INV-20 | Se corrige la ficha; la historia no parte de cero |
| **El modelo ya usa la quincena**, dentro del factor de calendario: inicio de mes (días 1 a 3) ×1,284, quincena ×0,893 y fin de mes ×0,93, aplicados en todos los meses | El cambio posible es corregir esos tramos o agregar variables, no «crear» la quincena |
| **Inconsistencia anotada en el código** (`notebooks/exportar_parametros_features.py`): la quincena se estimó con los días 15 a 17 de los meses ordinarios y se aplica al día 15 y al último del mes, en todos los meses. Se conservó por paridad con el entrenamiento, «a revisar en un reentrenamiento» | El candidato A la corrige |
| **La prima ya se estimó** en el notebook 03: ×1,05, con intervalo de 1,00 a 1,09, y quedó fuera por no tener un efecto claro | Se vuelve a medir dentro del candidato B |
| **La exploración de INV-63 (17-nov) ya probó** la fracción de días de quincena y de prima en la ventana, junto con variables de temporada. Mejoró la búsqueda (+3,1 % de costo), pero la ganancia se concentró de noviembre a febrero (la temporada) y no se confirmó de mayo a septiembre | La temporada es de INV-81; aquí se aíslan los días de pago, que sí ocurren todos los meses |
| **Los datos muestran que el efecto del pago está en la primera semana del mes** (tabla abajo): los días 1 a 7 venden entre 1,3 y 1,6 veces lo normal y el día 8 cerca de 1,2, todos los años. El modelo solo marca los días 1 a 3 | Es el cambio con más posibilidad de aportar |
| **La quincena del 15 y el fin de mes no se notan** (entre 0,93 y 1,09, sin dirección fija), aunque hoy el modelo les aplica un factor a la baja | El candidato A deja que la regla del notebook 03 decida si se quedan |
| **La prima de junio no se nota:** del 10 al 30 de junio la venta queda entre 0,97 y 1,04 de lo normal. La de diciembre se confunde con la temporada, que ya cubren los bloques de diciembre | Se mide igual (decisión del usuario) y la regla decide |
| **El calendario de eventos locales del negocio no está** | Sin eventos (decisión del usuario): se anota en la ficha |
| **Los insumos para repetir la evaluación existen:** las ventas hasta el 30-sep-2026 (`data/processed_real/operacion_2026-09-30`), las dos fotos de inventario y el código de INV-63 (`16_holdout_2026.py`, `17_exploracion_2026.py`). Las matrices del 17-nov ya no están | Se reconstruyen con el mismo código; las filas de 2026 deben coincidir con las de la evaluación |

**Perfil de la venta por día del mes** (venta diaria del negocio frente a su mediana de 29 días, sin diciembre, enero ni festivos):

| Año | Días 1-3 | Días 4-7 | Día 8 | Días 9-14 | Días 15-17 | Días 18-27 | Días 28-31 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2022 | 1,24 | 1,33 | 1,25 | 1,03 | 0,93 | 0,97 | 0,97 |
| 2023 | 1,51 | 1,49 | 1,16 | 0,96 | 0,98 | 0,98 | 0,97 |
| 2024 | 1,50 | 1,47 | 1,17 | 1,01 | 0,96 | 1,01 | 1,01 |
| 2025 | 1,59 | 1,36 | 1,18 | 0,99 | 1,09 | 0,98 | 1,01 |
| 2026 | 1,43 | 1,51 | 1,29 | 0,97 | 1,00 | 0,98 | 1,07 |

## 3. Decisiones

| Decisión | Qué se decidió | Origen |
| --- | --- | --- |
| **Orden en el sprint** | INV-75 primero, luego INV-81 y después INV-80; cierre de la codificación el 23-dic | Usuario, 13-dic |
| **Candidatos** | Dos, contra la receta vigente reentrenada: A, los tramos del mes corregidos en el factor de calendario; y B, tres variables nuevas de días de pago | Usuario, 13-dic |
| **Evaluación** | La misma partición de la exploración de INV-63: elegir con tres periodos hasta el 3-may-2026 y confirmar una sola vez con 9 orígenes de mayo a septiembre | Usuario, 13-dic |
| **Prima** | Dentro del candidato B, como variable; la regla decide | Usuario, 13-dic |
| **Eventos locales** | Fuera: solo quincenas y primas, anotado en la ficha | Usuario, 13-dic |
| **Límite** | Miércoles 16-dic. Si la integración de B no alcanza, entra solo A y B queda anotado | Usuario, 13-dic |
| **Con qué se compara en la confirmación** | Con la receta vigente reentrenada con los mismos datos, para aislar el efecto de los días de pago. La comparación con el paquete congelado se reporta sin decisión; llevar un paquete nuevo a producción sigue pidiendo la regla de INV-62 | Propuesta |
| **El último periodo** | El criterio 3 de la ficha («no la contradice el último periodo») se vuelve la condición (d) de la selección: en el tercer periodo de búsqueda, la mejora puntual del costo no es negativa | Propuesta |
| **Cómo se estiman los tramos de A** | Con la regresión del notebook 03, solo con 2022 a 2024, y entra cada tramo cuyo intervalo no cruza 1,0; los demás eventos conservan sus factores | Propuesta |

## 4. Diseño

### 4.1 Candidatos

| Candidato | Qué cambia | Integración si gana |
| --- | --- | --- |
| Receta vigente reentrenada | Nada: la referencia | — |
| **A · tramos del mes corregidos** | Las 14 variables de siempre; el factor de calendario usa los tramos reestimados con 2022 a 2024: primera semana (días 1 a 7), día 8, quincena (días 15 a 17) y fin de mes (día 28 o más), solo en meses ordinarios (febrero a noviembre). Entra cada tramo cuyo intervalo no cruza 1,0 | Barata: cambian los parámetros del paquete y `features.py` acepta un rango de días y una lista de meses por evento |
| **B · variables de días de pago** | Las 14 de siempre, más la fracción de los días hábiles de la ventana en la primera semana del mes, en días de pago de quincena (el 15 y el último día del mes, o el hábil anterior si no es hábil) y en el periodo de prima | Mayor: tres variables nuevas en `features.py`, en la receta y en el paquete, con su prueba de paridad |

Las variables de B se calculan con el calendario de los días de la ventana, que se conoce de antemano: no hay fuga temporal. El
modelo, la calibración por estrato y los hiperparámetros son los de la receta vigente.

### 4.2 Cómo se corre

Un orquestador nuevo, `notebooks/20_dias_de_pago.py`, con tres etapas que reutilizan el código de INV-63:

1. **Preregistro:** sube `preregistro_dias_de_pago_2026.json` a MLflow (experimento `EDA-fix-nivel1-20-dias-de-pago-2026`)
   antes de cualquier estimación.
2. **Matriz y tramos:** reconstruye las filas del holdout y la matriz de la exploración con `16_holdout_2026.py` y
   `17_exploracion_2026.py` (compuertas incluidas: la serie 2022-2025 con su huella y las filas de 2026 iguales a las de la
   evaluación); estima los tramos de A con 2022 a 2024 y los registra (run `tramos`); agrega el factor de A y las variables de B.
3. **Búsqueda y confirmación:** los tres candidatos en los tres periodos, la regla de selección registrada (run `busqueda`) y,
   si hay elegido, la confirmación una sola vez (run `confirmacion`).

Las funciones nuevas (tramos, días de pago, variables de B y la regla con la condición del último periodo) van en un módulo puro con
pruebas sintéticas, como `exploracion_2026.py`. Las filas quedan fuera de git; a MLflow van solo agregados.

### 4.3 Si el candidato se adopta

- **`ml_service/prediccion/features.py`:** con A, un evento de calendario acepta un rango de días y una lista de meses; con B,
  calcula las tres variables. Los dos cambios son compatibles con el paquete actual: sus parámetros no los usan.
- **Parámetros y paquete:** los parámetros nuevos viajan con el paquete que se entrene con ellos (`nivel1_parametros_features.json`
  está dentro del paquete y de sus huellas). Mientras producción sirva el paquete congelado, no cambia nada visible.
- **Receta del reentrenamiento** (INV-62): calcula el factor o las variables nuevas al armar la matriz, con la prueba de paridad
  entre el entrenamiento y el servicio.
- **Producción:** el paquete reentrenado con la receta nueva va al lote del 23-dic solo si supera al congelado con la regla de
  INV-62.

### 4.4 Si no se adopta

Se documenta el resultado completo (los factores estimados, las tres comparaciones por periodo y la confirmación, si se corrió) y
la ficha cierra con la decisión registrada. La inconsistencia de la quincena queda anotada para INV-81, que también cambia la receta.

## 5. Criterios de aceptación

| Criterio | Cómo se cumple |
| --- | --- |
| 1, variables de quincena y prima sin fuga | Candidato B: días de pago de quincena y periodo de prima, más la primera semana del mes, con el calendario de la ventana y pruebas de fuga |
| 2, evaluación preregistrada | `preregistro_dias_de_pago_2026.json` en git y en MLflow antes de estimar o entrenar; walk-forward con purge y confirmación en los orígenes de 2026 |
| 3, se adopta solo con intervalo por encima de 0 y sin contradicción del último periodo | La regla de selección (con la condición del tercer periodo) y la confirmación frente a la receta vigente reentrenada |

## 6. Casos de prueba

| Caso | Entrada | Resultado esperado | Tipo |
| --- | --- | --- | --- |
| Primera semana | Ventanas que cruzan o no el inicio de mes | La fracción cuenta solo los días 1 a 7 hábiles de la ventana | Unitaria |
| Día de pago | Un día 15 o un fin de mes en domingo o festivo | Se marca el hábil anterior | Unitaria |
| Prima | Junio y diciembre | Solo los días del periodo de `dim_tiempo` | Unitaria |
| Sin fuga temporal | Un origen | Solo usa el calendario de la ventana, que se conoce de antemano | Unitaria |
| Tramos de A | Una serie sintética con un efecto conocido en la primera semana | La regresión lo recupera; un tramo sin efecto queda fuera | Unitaria |
| Rango y meses en el factor | Un evento con días 15 a 17 en meses ordinarios | Se activa solo en esos días y meses; los eventos de siempre dan el mismo factor de antes | Unitaria (`ml_service`) |
| Regla de selección | Comparaciones sintéticas | Elige bien, también cuando el último periodo contradice | Unitaria |
| Compuertas | La matriz reconstruida | Serie 2022-2025 con su huella y filas de 2026 iguales a las de la evaluación | Integración |
| Paridad (si se adopta) | Variables del servicio frente a la matriz | Idénticas | Integración |

## 7. Plan

| Día | Qué |
| --- | --- |
| Lunes 14 | Aprobación de este documento; preregistro en MLflow; matriz reconstruida y tramos estimados |
| Martes 15 | Búsqueda, selección y, si hay elegido, confirmación |
| Miércoles 16 | Integración del elegido (o documentación del resultado), decisión en Confluence y Jira |

## 8. Riesgos

| Riesgo | Mitigación |
| --- | --- |
| La definición de los tramos se eligió mirando datos que incluyen los periodos de prueba | Se declara en el preregistro; los factores se estiman solo con 2022 a 2024 y la confirmación es una sola, contra la receta sin el cambio |
| El modelo ya aprende parte del efecto con las ventas recientes de la ventana anterior, así que la mejora puede ser pequeña | Es un resultado válido y queda documentado, como en la decisión 45 |
| Reconstruir la matriz tarda más de lo previsto | Es el mismo código de INV-63; si se pasa del martes, se corre la búsqueda solo con A |
| Un paquete con el factor nuevo y el servicio con los parámetros viejos (o al revés) rompen la paridad | Los parámetros viajan dentro del paquete y el servicio lee los del paquete que sirve |

## 9. Resultado (13-dic-2026)

Se corrió el 13 de diciembre, antes del límite del 16, con el protocolo preregistrado y su desviación 1 (la bodega de evaluación).
Todo queda en MLflow, experimento `EDA-fix-nivel1-20-dias-de-pago-2026`: los runs `preregistro_dias_de_pago_v1`, `tramos` y
`busqueda`. **Veredicto: no se adopta ningún candidato.** La receta vigente se queda como está y, como dice el protocolo, la
confirmación no se corrió: los 9 orígenes de mayo a septiembre no se tocaron.

### 9.1 Tramos del mes (candidato A)

Regresión conjunta sobre los días hábiles de 2022 a 2024, solo en meses ordinarios.

| Tramo | Factor | Intervalo del 95 % | ¿Entra al factor? |
| --- | --- | --- | --- |
| Primera semana (días 1 a 7) | 1,354 | 1,307 a 1,403 | Sí |
| Día 8 | 1,188 | 1,094 a 1,290 | Sí |
| Quincena (días 15 a 17) | 0,927 | 0,882 a 0,974 | Sí |
| Fin de mes (día 28 o más) | 0,981 | 0,936 a 1,028 | No, el intervalo cruza 1 |

El efecto de la primera semana del mes es claro en la venta del negocio, como mostró la revisión del 13-dic.

### 9.2 Búsqueda (orígenes de julio de 2025 al 3 de mayo de 2026)

Mejora frente a la receta vigente reentrenada con los mismos datos (positiva = mejor), con su intervalo del 95 % por bootstrap de
productos. La cobertura de la receta vigente fue 0,893 y su WAPE, 41,7 %.

| Candidato | Costo | WAPE | Cobertura | Julio a dic. 2025 | Ene. y feb. 2026 | Mar. a may. 2026 |
| --- | --- | --- | --- | --- | --- | --- |
| A, tramos corregidos | −0,74 % [−1,36; −0,06] | −1,14 % [−2,24; −0,39] | 0,899 | −1,24 % | +2,38 % | −2,12 % [−2,81; −1,45] |
| B, variables de días de pago | −0,32 % [−1,14; +0,43] | −0,55 % [−1,33; −0,04] | 0,896 | −0,07 % | +1,75 % | −2,66 % [−3,99; −1,22] |

| Condición de la regla | A | B |
| --- | --- | --- |
| Mejora el costo con intervalo por encima de 0 | No (empeora con intervalo bajo 0) | No (el intervalo cruza 0) |
| No empeora el WAPE | No | No (empeora poco, pero con intervalo bajo 0) |
| Cobertura a 0,05 o menos de 0,893 | Sí | Sí |
| No lo contradice el último periodo | No | No |

Por mes del origen, A mejora el costo en 4 de 11 meses y B en 5. Los dos ganan en enero de 2026 (+3,5 % y +3,7 %) y pierden en marzo
y mayo.

### 9.3 Lectura

- **Corregir los tramos empeora el pronóstico** aunque el efecto en la venta del negocio es real. El factor de calendario mide la venta
  total del negocio en valor; la rama intermitente pronostica unidades por producto y sucursal, que casi nunca siguen ese perfil, y
  el modelo ya toma el nivel reciente de cada par con sus ventas de las últimas semanas.
- **Las variables de B no aportan:** el costo queda igual dentro del intervalo y el WAPE empeora un poco.
- **La única ganancia es de enero y febrero**, como en la exploración de INV-63, donde la ganancia se concentró de noviembre a
  febrero. Es la temporada, que es el alcance de INV-81, no los días de pago.
- **La inconsistencia de la quincena** (estimada con los días 15 a 17 y aplicada al 15 y al último del mes) se corrigió dentro de A y
  no mejoró nada; no hace falta revisarla en INV-81 salvo que cambie cómo se arma el factor.

### 9.4 Hallazgos de la corrida

- La matriz de la exploración ya traía la fracción de la ventana en el periodo de prima (`frac_prima`). Se calcula igual que la de B
  (diferencia 0); la etapa `variables` lo comprueba y conserva una sola columna.
- En 2022 el negocio abría todos los días, así que una ventana de 15 días hábiles podía caer entera entre dos días de pago (por
  ejemplo, del 16 al 30 de marzo). Es correcto que esas ventanas tengan cero días de pago.

### 9.5 Qué queda en el código

- `ml_service/prediccion/features.py` conserva el rango de días y la lista de meses en los eventos de calendario. Con los
  parámetros actuales el factor es idéntico (lo prueba `test_features.py`), y hace falta para reproducir el candidato A.
- `notebooks/dias_de_pago.py`, `notebooks/20_dias_de_pago.py` y sus pruebas quedan para repetir la evaluación con más datos.
- No cambian la receta del reentrenamiento, los parámetros, el paquete ni producción.

### 9.6 Criterios de aceptación

| Criterio | Resultado |
| --- | --- |
| 1, variables de quincena y prima sin fuga | Se cumple: las tres variables de B, con pruebas de fuga |
| 2, evaluación preregistrada | Se cumple: el protocolo quedó en git (858ff6a) y en MLflow antes de estimar o entrenar |
| 3, se adopta solo con intervalo por encima de 0 y sin contradicción del último periodo | Se cumple: ningún candidato mejora, así que no se adopta |
