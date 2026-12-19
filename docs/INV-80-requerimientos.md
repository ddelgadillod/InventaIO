# INV-80 · Pronóstico con modelos propios de 7 y 30 días hábiles · Requerimientos

| Campo | Valor |
| --- | --- |
| Jira | INV-80 «Pronóstico con modelos propios de 7 y 30 días hábiles» · Sprint 9 · límite: 23-dic |
| Depende de | INV-62 (receta del reentrenamiento y regla de promoción), INV-79 (fecha y rango elegidos), INV-81 (venta del año anterior y piso estacional) e INV-73 (estratos de la calibración) |
| Rama | `feature/INV-80-horizontes`, desde `develop` (`bcc372f`) |
| Protocolo | `notebooks/preregistro_horizontes_2026.json`, registrado el 17-dic antes de armar las matrices de 7 y 30 días (commit 6de48f4) |
| Resultado | Entran los dos horizontes (17-dic): sección 9 |

Revisión del 17 de diciembre de 2026 contra `develop` y la bodega de operación (ventas hasta el 30-sep-2026). Las decisiones del
usuario salen del formulario de ese día; las marcadas como «propuesta» son técnicas y quedan a su aprobación junto con este documento.

## Términos

| Término | Qué significa aquí |
| --- | --- |
| Horizonte | Los días hábiles que suma el pronóstico: 15 (el de hoy), 7 o 30 |
| Paquete | Los modelos de las tres ramas (intermitente y las dos suaves) de un horizonte, con su calibración y sus huellas |
| Reparto | Lo que da hoy un rango de 7 días: la mediana de la ventana de 15 multiplicada por 7/15 |
| Ventanas encadenadas | Lo que da hoy un rango de 30 días: la mediana de la ventana de 15 que empieza en el rango más la de la ventana siguiente, con las mismas variables y el calendario de cada una |
| Cantidad de reposición | El cuantil de negocio (0,893) del pronóstico: lo que conviene tener para la ventana |
| Costo | 0,25 por unidad faltante y 0,03 por unidad sobrante de la cantidad de reposición |

## 1. Historia de Jira

Como usuario del negocio, quiero pronósticos de una semana y de un mes con su propia cantidad de reposición, para planear pedidos de
otro largo sin depender de repartir la ventana de 15 días hábiles. Criterios: (1) cada horizonte cumple las reglas de la evaluación
registrada (precisión, costo y calibración) o queda documentado por qué no entra; (2) con un rango de 7 o de 30 días hábiles, la
respuesta trae la mediana y la cantidad de reposición del modelo de ese horizonte; (3) el reentrenamiento programado entrena y evalúa
también esos horizontes; (4, deseable) Vera entiende un año o un mes sueltos y los traduce a fechas completas.

## 2. Hallazgos al contrastar con lo construido

| Hallazgo (17-dic) | Consecuencia |
| --- | --- |
| **El negocio vende los siete días.** Solo cierra el 1 de enero y el Viernes Santo. Desde 2024, una semana tiene 7 días hábiles (salvo las de esos cierres) y un mes entre 28 y 31 | 7 días hábiles son una semana y 30 son un mes: los horizontes de la historia son «la semana» y «el mes» para quien usa la aplicación |
| **Hoy un rango de otro largo es solo la mediana, aproximada** (decisión 53): reparto para 7 días y ventanas encadenadas para 30. No hay cantidad de reposición, porque un cuantil no se reparte ni se suma | Es la referencia contra la que se mide cada modelo nuevo |
| **Evidencia previa** (cuaderno 10, septiembre de 2026, con la receta de entonces): en la rama intermitente, el modelo relativo le gana a la media móvil a 7 días (+7,5 % de WAPE, intervalo de 6,9 a 8,2) y a 30 días (+4,3 %, de 2,9 a 5,7). En la suave no perecedera gana a 7 y no a 30; en la perecedera no gana en ninguno. No se comparó con el reparto | Hay señal en la rama que pesa (98 % de las filas), pero la comparación que importa está por hacer |
| **El reentrenamiento y el servicio están fijos en 15 días:** la matriz (`ex.HORIZONTE`), la exportación del paquete, los parámetros (`horizonte: 15`) y el API, que responde 422 a cualquier otro horizonte | Hay que parametrizar por horizonte la receta, el cargador de modelos, el pronóstico de un par y el router |
| **Las variables no dependen del horizonte, salvo tres:** el factor de calendario y la venta del año anterior se miden en la ventana objetivo, y la base del modelo relativo es nivel × horizonte + 1 | Los tres horizontes comparten el cálculo de las variables; cambian la ventana y la base. El piso de temporada se generaliza sin cambios |
| **La matriz de hoy:** 543 mil filas, 104 orígenes (uno cada 15 días hábiles desde febrero de 2022), 183 MiB. En la máquina de tareas (4 GiB) el reentrenamiento tarda 11 minutos con 1,74 GiB de pico | Con un origen cada 7 días la matriz de 7 se duplicaría y arriesgaría esa memoria; con la misma rejilla de 15, cada horizonte cuesta lo mismo que hoy |
| **Compras, traslados, el lote semanal y la calibración usan la ventana de 15** | No cambian. El monitoreo de la calibración de 7 y 30 días queda fuera |

## 3. Decisiones

| Decisión | Detalle | Quién |
| --- | --- | --- |
| Cuándo se usa el modelo propio | Con un rango de exactamente 7 o 30 días hábiles, o con `horizonte` 7 o 30 en el API, sale la mediana y la cantidad de reposición de ese modelo. Otros largos siguen aproximados, como hoy | Usuario, 17-dic |
| Regla de entrada | Frente a lo de hoy, como la promoción del reentrenamiento: costo con intervalo por encima de 0, WAPE no peor y cobertura a ±0,05 por rama y estrato, en los últimos 12 orígenes con ventana completa. Si un horizonte no entra, sigue aproximado y queda documentado | Usuario, 17-dic |
| Matriz | Un origen cada 15 días hábiles para los tres horizontes, con las mismas variables y los hiperparámetros de hoy, sin búsqueda | Usuario, 17-dic |
| Vera con un mes o un año sueltos | Solo si sobra tiempo antes del 23-dic; si no, se anota en la ficha y pasa al backlog | Usuario, 17-dic |
| Referencia justa | El modelo de 15 días se reentrena en cada corte con las mismas filas que el candidato y de ahí salen el reparto y las ventanas encadenadas. El paquete vigente ya vio 2026, así que compararlo daría ventaja a la referencia | Propuesta |
| Reposición de referencia | 7 días: el cuantil de negocio de 15 por 7/15. 30 días: la suma de los cuantiles de las dos ventanas encadenadas | Propuesta |
| Ramas suaves | La base de hoy (media móvil con cuantil empírico) medida a 7 y 30 días. Se reporta su cobertura; la regla se aplica a la rama intermitente, como en la promoción | Propuesta |
| Rango de 15 días exactos | También se pronostica con su modelo, con la cantidad de reposición y sin el `rango` aproximado (hasta hoy daba el reparto con factor 1: la misma mediana, sin reposición) | Propuesta |
| Producción | Con la versión final del Release 5 (v5.0.0) | Propuesta |

## 4. Diseño

### 4.1 Evaluación

Un orquestador por etapas, `notebooks/22_horizontes.py`, con el código de la receta (`reentrenar_nivel1.py`) parametrizado por
horizonte, sobre la bodega de operación. Cada etapa queda en MLflow, experimento `EDA-fix-nivel1-22-horizontes-2026`.

1. **Preregistro:** el protocolo en git y en MLflow, antes de todo.
2. **Matrices:** 7, 15 y 30 días con la misma rejilla (un origen cada 15 días hábiles, anclada en el último origen con la ventana
   completa de cada horizonte). La de 15 es la de hoy.
3. **Evaluación walk-forward** (`re_.cortes_walk_forward`): los últimos 12 orígenes de cada horizonte en tres cortes de cuatro.
   En cada corte, con las filas cuya ventana termina antes del primer origen (purge):
   - el candidato: el modelo relativo del horizonte, calibrado por estrato como hoy;
   - la referencia: el modelo de 15 días con las mismas filas, con el reparto (7) o las ventanas encadenadas (30).
4. **Reglas** (sección 4.2) sobre la rama intermitente; la cobertura de las ramas suaves se reporta.
5. **Exportación** del paquete de cada horizonte que entra, con la receta y con todas las filas.

### 4.2 Reglas (por horizonte)

| Regla | Qué | Criterio |
| --- | --- | --- |
| E1 | Costo frente a la referencia | Mejora con intervalo del 95 % por encima de 0 (bootstrap de productos, 2000 repeticiones, semilla 0) |
| E2 | WAPE de la mediana frente a la referencia | No empeora: extremo alto de la mejora de 0 o más |
| E3 | Calibración | Cobertura de la rama y de cada estrato con 200 filas o más a 0,05 o menos de 0,893 |

Son las reglas de la promoción del reentrenamiento (`ex.reglas_confirmacion`). Si un horizonte no las cumple, no tiene paquete: sus
rangos siguen aproximados y la razón queda en la decisión.

### 4.3 Servicio de predicción

- **Paquetes por horizonte** en `models/`, con sus huellas en `SHA256SUMS`: `nivel1_h7_*.joblib` y `nivel1_h30_*.joblib` (una por
  rama) y `nivel1_h7_parametros_features.json` y `nivel1_h30_parametros_features.json` (los de 15 con su `horizonte`). Los de 15
  conservan sus nombres.
- **El cargador** sube los horizontes que tengan sus archivos; uno sin paquete no se ofrece.
- **El pronóstico de un par** recibe el horizonte: la ventana, el factor de calendario, la venta del año anterior, la base y el piso de
  temporada se miden con él. El lote, las compras, los traslados y la calibración siguen con 15.
- **El router:**
  - `horizonte` acepta 15 y los horizontes con paquete; otro responde 422 con los disponibles;
  - un rango (`fecha_fin`) de exactamente 7, 15 o 30 días hábiles, con paquete, responde como un pronóstico de ese horizonte: la ventana
    es el rango, con la mediana y la cantidad de reposición, sin el objeto `rango` aproximado. Con `fecha_fin` manda el largo del rango;
  - otros largos, como hoy.
- **La respuesta** dice el horizonte en `horizonte_dias`, y la interpretación lo usa.

### 4.4 Core API, Predicciones y Vera

- **Core API:** `horizonte` acepta 7, 15 y 30 y lo valida el servicio de predicción. OpenAPI regenerado.
- **Predicciones:** un selector de plazo, «1 semana (7 días hábiles)», «15 días hábiles» y «1 mes (30 días hábiles)», que pide ese
  horizonte y muestra la cantidad de reposición. Un rango elegido de 7 o 30 días también la muestra. Los textos fijos de «15 días»
  pasan a usar el horizonte de la respuesta.
- **Vera:**
  - la herramienta de pronóstico acepta el plazo («la próxima semana», «el próximo mes») y pide el horizonte;
  - su tarjeta muestra la cantidad de reposición de 7 y 30 días;
  - el cierre («Pronóstico de los N días hábiles desde…») usa el horizonte de la respuesta;
  - un mes o un año sueltos (criterio 4) solo si sobra tiempo.

### 4.5 Reentrenamiento programado

`reentrenar_nivel1.py` recorre los horizontes que tienen paquete (15 siempre): para cada uno arma su matriz con la misma rejilla, evalúa
el candidato frente a su vigente con la regla de promoción y exporta los que pasan. Una sola rama del candidato lleva todos los
paquetes promovidos, y cada horizonte deja su corrida en MLflow. El tiempo se multiplica por el número de horizontes (unos 35 minutos
en la máquina de tareas); la memoria no cambia.

## 5. Criterios de aceptación

| Criterio | Cómo se cumple |
| --- | --- |
| 1, cada horizonte con su regla | El preregistro y las reglas de 4.2; el resultado de cada horizonte en la decisión |
| 2, la respuesta de 7 y 30 días | Sección 4.3, con las pruebas del router |
| 3, el reentrenamiento de los horizontes | Sección 4.5 |
| 4 (deseable), Vera con un mes o un año sueltos | Al final, si sobra tiempo; si no, en la ficha y al backlog |

## 6. Casos de prueba

| Caso | Entrada | Resultado esperado | Tipo |
| --- | --- | --- | --- |
| Rango de 7 días | Una semana | La mediana y la reposición del paquete de 7, sin `rango` aproximado | Integración (`ml_service`) |
| Rango de 10 días | Un largo sin modelo propio | La mediana aproximada, como hoy | Integración (`ml_service`) |
| Horizonte sin paquete | `horizonte` 30 sin sus archivos | 422 con los horizontes disponibles | Unitaria (`ml_service`) |
| Variables por horizonte | El factor, la venta del año anterior y la base a 7 y 30 días | Iguales en el servicio y en la matriz | Integración |
| Piso a 7 días | Un estacional en una semana de diciembre | El piso medido en esa semana | Unitaria (`ml_service`) |
| Huellas | Los paquetes nuevos | `SHA256SUMS` válido en el CI | CI |
| Predicciones | El plazo de una semana | La cantidad de reposición de 7 días | Unitaria (web) |
| Vera | «¿Cuánto se va a vender la próxima semana?» | La tarjeta con la reposición de 7 días y el cierre de 7 | Unitaria (`nlp_agent`) |
| Reentrenamiento | Los tres horizontes | Una corrida por horizonte y una sola rama con los promovidos | Unitaria y corrida local |

## 7. Plan

| Día | Qué |
| --- | --- |
| Jueves 17 | Aprobación de este documento |
| Viernes 18 | Preregistro; la receta parametrizada por horizonte; la evaluación de 7 y 30 días |
| Sábado 19 | Resultado y paquetes; el servicio de predicción con sus pruebas |
| Domingo 20 | Core API, Predicciones y Vera |
| Lunes 21 | El reentrenamiento de los tres horizontes y los PR |
| Martes 22 | Staging; Vera con un mes o un año sueltos, si sobra tiempo |
| Miércoles 23 | Corte: decisión en Confluence y cierre en Jira |

## 8. Riesgos

- **Que ningún horizonte entre.** Es un resultado válido: los rangos siguen aproximados y queda documentado, como en las decisiones 45
  y 102.
- **La ventana de 30 días con orígenes cada 15** hace que las ventanas de orígenes vecinos se solapen. Para entrenar no es un problema;
  el intervalo por bootstrap de productos lo absorbe en la evaluación.
- **Los últimos 12 orígenes de cada horizonte no son los mismos:** el de 30 días necesita la ventana completa, así que se evalúa con
  orígenes de marzo a agosto de 2026, y el de 7, de abril a septiembre.
- **El tiempo del reentrenamiento** se triplica en la máquina de tareas (unos 35 minutos, centavos de costo).
- **El plazo:** seis días hasta el corte. Lo que no alcance se anota en la ficha, empezando por el criterio deseable.

## 9. Resultado (17-dic-2026)

Se corrió el 17 de diciembre con el protocolo preregistrado, sobre la bodega de operación (ventas hasta el 30-sep-2026). Todo queda
en MLflow, experimento `EDA-fix-nivel1-22-horizontes-2026`: los runs `preregistro_horizontes_v1`, `matrices`, `evaluacion_h7`,
`evaluacion_h30` y `exportacion`. **Veredicto: entran los dos horizontes.**

### 9.1 Matrices

| Horizonte | Filas | Orígenes | Último origen |
| --- | --- | --- | --- |
| 15 días | 543.173 | 106 | 15-sep-2026 |
| 7 días | 554.098 | 109 | 23-sep-2026 |
| 30 días | 528.977 | 103 | 31-ago-2026 |

La de 15 días es idéntica a la del reentrenamiento del 14-dic: parametrizar la receta no cambió nada.

### 9.2 Evaluación (rama intermitente, últimos 12 orígenes en tres cortes)

| Horizonte | Orígenes | Filas | Costo frente a lo de hoy | WAPE frente a lo de hoy | Cobertura (objetivo 0,893) | Cobertura de lo de hoy | Reglas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 7 días (con la desviación 1) | 11-abr a 23-sep | 86.443 (3513 productos) | +4,2 % [+2,5; +6,6] | +2,2 % [+1,6; +2,7] | 0,894 (cabeza 0,869, medio 0,880, cola 0,898) | 0,862 | E1, E2 y E3: **entra** |
| 30 días | 18-mar a 31-ago | 85.917 (3502 productos) | +2,3 % [+0,3; +4,1] | +0,2 % [−0,2; +0,5] | 0,887 (cabeza 0,875, medio 0,881, cola 0,888) | 0,930 | E1, E2 y E3: **entra** |

Mejora positiva = el modelo propio pierde menos que lo de hoy. Lo de hoy es el modelo de 15 días reentrenado en cada corte con los
mismos datos: el reparto (×7/15) para 7 días y las dos ventanas encadenadas para 30.

- **7 días:** el reparto se queda corto (cubre 0,862): reparte una ventana de 15 que no ve la semana concreta. El modelo propio cubre lo
  que debe y mejora la mediana.
- **30 días:** la mediana queda igual (el encadenado ya la daba bien) y la ganancia está en la reposición: sumar los cuantiles de dos
  ventanas cubre de más (0,930), y el modelo propio vuelve al objetivo con un costo menor.
- **Ramas suaves** (la base de hoy medida en el horizonte, sin regla): la no perecedera cubre 0,928 a 7 días y 0,908 a 30; la
  perecedera, 0,170 y 0,180 con su objetivo de 0,167.

### 9.3 Paquetes

Exportados con la receta y todas las filas sin máscara: `models/nivel1_h7_*` y `models/nivel1_h30_*` (las tres ramas, los parámetros y
los metadatos), con sus huellas en `SHA256SUMS`. En el servicio suman menos de 35 MiB de memoria.

### 9.4 Desviación 1: la venta del año anterior de una semana

En staging, ya integrados los paquetes, un producto navideño daba 0 para la semana y no tenía piso de temporada, mientras que a 15 y
30 días sí. La causa era la regla de INV-81: exige 10 días hábiles del negocio en las fechas del año anterior, pensada para ventanas de
15 días, y una semana nunca llega a 10. Así, la variable quedaba sin dato en todas las ventanas de 7 días y el piso nunca se aplicaba.

- **Corrección:** el mínimo es el menor entre 10 y dos tercios de los días de la ventana. Con 15 y 30 días sigue en 10, así que sus
  matrices y paquetes no cambian; con 7 días pasa a 5.
- **Lo que se repitió**, declarado en el preregistro antes de correr: la matriz de 7 días y su evaluación, con las mismas reglas,
  orígenes y referencia (runs `matriz_h7_desviacion1` y `evaluacion_h7` con el motivo).
- **Resultado:** la primera corrida daba +3,5 % de costo [+2,1; +5,2] y +2,0 % de WAPE; con la variable informada, +4,2 % [+2,5; +6,6]
  y +2,2 %. El paquete de 7 días se exportó de nuevo; los de las ramas suaves y los parámetros no cambiaron.

