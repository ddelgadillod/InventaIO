# INV-73 · Monitoreo de la calibración del pronóstico en producción · Requerimientos

| Campo | Valor |
| --- | --- |
| Jira | INV-73 «Monitoreo de la calibración del pronóstico en producción» · 5 puntos de historia · Sprint 9 · fecha límite 18-dic |
| Depende de | INV-62 (reentrenamiento programado), INV-63 (regla de calibración y reconstrucción de predicciones) e INV-69 (producción y máquina de tareas) |
| Rama | `feature/INV-73-calibracion`, desde `develop` (`034e9e7`) |

Revisión del 12 de diciembre de 2026 contra `develop` y los datos cargados. Las decisiones del usuario salen de los dos
formularios de ese día; las marcadas como «propuesta» son técnicas y quedan a su aprobación junto con este documento.

## Términos

| Término | Qué significa aquí |
| --- | --- |
| Cobertura | Fracción de filas en las que lo vendido en la ventana quedó por debajo o igual al límite de negocio del pronóstico |
| Objetivo de negocio | La cobertura que busca cada rama según los costos validados: 0,893 en las ramas no perecederas (intermitente y suave no perecedera) y 0,167 en la suave perecedera |
| Rama y estrato | Las tres ramas del motor (intermitente, suave no perecedera y suave perecedera) y los estratos de volumen del par (cabeza, medio y cola) |
| Origen | El día hábil con cuyos datos se pronostica; la ventana son los 15 días hábiles siguientes |
| Mes evaluado | El último mes calendario con las ventas completas. Hoy es septiembre de 2026 |
| Predicción reconstruida | La que habría servido el motor vigente en un origen pasado: los paquetes de `models/` y las features de `ml_service/prediccion/features.py` con los datos hasta ese origen |
| Predicción guardada | La que el servicio sirvió de verdad en una semana, guardada en S3 para compararla cuando lleguen las ventas de su ventana |

## 1. Historia de Jira

Como científico de datos, quiero saber cada mes si el pronóstico sigue calibrado con las ventas reales, para corregirlo antes
de que las recomendaciones de compra se desvíen.

| Criterio | Tipo | Texto |
| --- | --- | --- |
| 1 | Obligatorio | Un proceso mensual calcula la cobertura real frente al objetivo por rama y por estrato, con las ventas nuevas cargadas por el ETL |
| 2 | Obligatorio | Cada corrida queda en MLflow con sus cifras y la versión de los datos |
| 3 | Obligatorio | Si una rama o un estrato con 200 filas o más se sale de ±0,05, queda un aviso visible y la acción registrada: reestimar el ajuste o las razones, sin tocar el modelo |
| 4 | Deseable | Tarjeta de calibración en la vista de predicciones |

Fuera de alcance: reentrenar automáticamente sin revisión (lo decide INV-62 con su regla). La deriva de los datos ya la entregó
INV-69 (comentario del 4-dic en la ficha).

## 2. Hallazgos al contrastar con lo construido

| Hallazgo (12-dic) | Consecuencia |
| --- | --- |
| **No llegan ventas nuevas.** Local, staging y producción tienen las ventas hasta el 30-sep-2026. La corrida semanal de la máquina de tareas responde «sin datos nuevos» | La corrida real se hace con septiembre de 2026. El proceso mensual reconoce por la huella de los datos que ya evaluó ese mes y no repite hasta que cambien |
| **Las predicciones no se guardan.** El servicio de pronóstico las calcula al vuelo y ninguna tabla ni archivo las conserva | Se reconstruyen para los orígenes pasados y, además, desde ahora se guardan cada semana las servidas |
| **El motor sabe pronosticar en una fecha pasada.** `pronosticar_lote` y `features_par` reciben la fecha de origen; el holdout de INV-63 (`notebooks/16_holdout_2026.py`) ya reconstruyó así las predicciones, a unos 7 s por origen | La reconstrucción reutiliza ese camino. No hace falta otro modelo ni otra receta |
| **La regla ya existe.** `notebooks/holdout_2026.py` tiene la regla de cobertura del preregistro: desvío máximo de 0,05 por rama y por estrato, 200 filas como mínimo y «insuficiente» por debajo | La regla se lleva al servicio de pronóstico (donde la exige la cobertura del 90 %) con las mismas constantes y los casos de la ficha |
| **La máquina de tareas no se conecta a la base de producción.** Compara la bodega de prueba con una huella guardada en S3 | Las predicciones guardadas van a S3, al bucket de la bodega, que la máquina de tareas ya lee |
| **Permisos de S3 acotados.** La máquina de producción solo escribe en `volcados/` del bucket de la bodega; la de tareas solo lee la huella de `volcados/produccion-inicial/` | Hace falta un prefijo nuevo, `predicciones/`, con escritura para producción y lectura para tareas. Lo aplica el usuario con OpenTofu |
| **El código del modelo en la máquina de tareas es el de producción.** `corrida.sh` usa el tag desplegado para el ETL, el modelo y la bodega | El paso mensual en AWS y el guardado semanal funcionan cuando el código de INV-73 esté en producción (sección 8) |
| **Todos los roles ven Predicciones** | La tarjeta muestra solo cifras globales por rama, sin detalle por sucursal, y la ve solo el gerente (propuesta) |

## 3. Decisiones

| Decisión | Qué se decidió | Origen |
| --- | --- | --- |
| **Predicciones que se comparan** | Se reconstruyen para el mes evaluado y, además, se guardan cada semana las servidas. Cuando haya predicciones guardadas con su ventana cubierta por las ventas, la corrida mensual las compara también y el aviso se decide con ellas | Usuario, 12-dic |
| **Mes de la corrida real** | Septiembre de 2026, el último cargado | Usuario, 12-dic |
| **Dónde corre y cómo avisa** | Un paso más de la corrida semanal de la máquina de tareas, que solo calcula cuando cambia el mes evaluado o la versión del modelo. Publica en CloudWatch, con una alarma al tema de avisos como la deriva, y se prueba con una descalibración simulada. En local se corre a mano | Usuario, 12-dic |
| **Tarjeta** | La calcula el servicio de pronóstico con su bodega, con el mismo módulo que la corrida mensual, y la guarda en caché hasta que cambien los datos o el modelo | Usuario, 12-dic |
| **Dónde se guardan las predicciones** | Archivos en S3, en `predicciones/` del bucket de la bodega, subidos por un temporizador semanal de la máquina de producción, dentro de su horario | Usuario, 12-dic |
| **Ficha de Jira** | Se actualiza y pasa a «En curso» cuando el usuario apruebe este documento, con el Sprint 9 ya iniciado | Usuario, 12-dic |
| **Orígenes del mes evaluado** | Los días hábiles cuya ventana de 15 días hábiles termina dentro del mes evaluado, **uno cada 5**, contados hacia atrás desde el más reciente. La propuesta era tomarlos todos y pasar a uno cada 5 si el primer cálculo en local tardaba más de 120 s: tardó 194 s (medición en la sección 4.2) | Propuesta, aplicada con la medición del 12-dic |
| **Fuente de los datos** | La bodega en PostgreSQL, con la misma lectura del servicio (`BodegaPostgres`): la del stack en local, la de cada ambiente para la tarjeta y la bodega de prueba de la corrida semanal en AWS. Así la tarjeta y MLflow dan la misma cifra con los mismos datos | Propuesta |
| **Semáforo de la tarjeta** | Dentro: desvío de 0,03 o menos. En el límite: más de 0,03 y hasta 0,05. Fuera: más de 0,05. Insuficiente: menos de 200 filas | Propuesta |
| **Quién ve la tarjeta** | El gerente. Las cifras son globales por rama, sin detalle por sucursal | Propuesta |
| **Acción registrada** | Rama intermitente: reestimar el ajuste por estrato. Ramas suaves: reestimar las razones. Nunca reentrenar ni cambiar el modelo desde este proceso | Ficha |

## 4. Diseño

### 4.1 Módulo del cálculo

`ml_service/prediccion/calibracion.py`, con funciones puras y probadas con casos fijos:

- `mes_evaluado(fechas_habiles)` y `origenes_del_mes(fechas_habiles, mes)`, según la sección 3;
- `coberturas(filas)`: cobertura, número de filas y objetivo por rama y por estrato;
- `evaluar(coberturas)`: la regla del preregistro, con estado `dentro`, `limite`, `fuera` o `insuficiente`, el desvío máximo y la acción registrada de cada rama fuera de tolerancia;
- `reconstruir(bodega, paquetes, origenes)`: las filas con el límite de negocio de cada par en cada origen y lo vendido en su ventana, con el camino de `pronosticar_lote`;
- `comparar_guardadas(archivos, ventas)`: lo mismo con las predicciones guardadas cuyas ventanas ya tienen ventas.

El resultado no lleva códigos de producto, nombres ni sucursales: solo ramas, estratos, filas, coberturas y fechas.

### 4.2 Comando

`python -m prediccion.calibracion`, desde `ml_service/`, con la conexión de la bodega por las variables del servicio:

1. lee la versión de los datos (fecha máxima y huella de las ventas) y la del modelo (`SHA256SUMS` de `models/`);
2. si MLflow ya tiene un run del experimento `INV-73-calibracion-pronostico` con las dos versiones iguales, termina con «sin datos nuevos» y devuelve el último resultado;
3. si no, reconstruye, compara las guardadas si hay, aplica la regla y registra el run: cifras por rama y estrato, versiones, origen de las predicciones (reconstruidas o guardadas), estado y acción;
4. escribe `calibracion.json` con el resumen sin datos del negocio.

Opciones: `--guardadas CARPETA` (archivos de predicciones guardadas) y `--simular-descalibracion FACTOR` (multiplica lo vendido para probar el aviso; el run queda marcado como simulado).

#### Medición del 12-dic (septiembre de 2026, bodega local)

| Rejilla | Orígenes | Lectura de la bodega | Cálculo | Memoria del proceso |
| --- | --- | --- | --- | --- |
| Todos los días hábiles | 30 | 25 s | 169 s | 1,4 GiB |
| Uno cada 5 (la que queda) | 6 | 31 s | 35 s | 1,4 GiB |

- La memoria la pone la lectura de las series de todos los pares, no el número de orígenes. Es la misma lectura que ya hace
  la recomendación de transferencias.
- Con uno cada 5, la rama perecedera y los estratos de la suave no perecedera quedan casi siempre con menos de 200 filas, es
  decir, «insuficientes». No se compensa tomando todos los orígenes: las ventanas de días seguidos comparten 14 de sus 15 días,
  así que las 200 filas serían en buena parte la misma observación repetida. Esas ramas se juzgan cuando un mes traiga más
  filas (o en el holdout anual).
- Con el comando: 55 s la corrida que calcula y registra, y 20 s la que encuentra la misma versión y responde «sin datos
  nuevos» (lee los datos para calcular su huella).

### 4.3 Guardado semanal

- `GET /api/predicciones/lote` (servicio de pronóstico, interno): un CSV comprimido con lo que sirve el motor hoy para todos
  los pares, como la recomendación de transferencias. Lleva la fecha de guardado, la de los datos y la de operación, la
  ventana, el código y la sucursal, la rama, el estrato, la mediana, el límite de negocio, el objetivo y la huella del
  modelo. El Core API no expone esta ruta.
- `scripts/guardar_predicciones.sh`, en la máquina de producción: pide el lote desde dentro del pod con un cliente mínimo y
  lo sube cifrado a `s3://<bucket de la bodega>/predicciones/<fecha>.csv.gz`. El archivo temporal se borra al salir.
- `inventaio-predicciones.service` y su temporizador, instalados por `despliegue/preparar_k3s.sh` solo en producción: los
  lunes a las 13:10, hora de Bogotá, recién encendida producción, con el proceso del servicio de pronóstico fresco (hasta
  el 14-dic-2026 era a las 14:00: ese día, pedido a mano después de la tarjeta y de las compras, el pod pasó su límite de
  memoria). Si la máquina estaba apagada, corre al encender, y el script espera a que el servicio de pronóstico esté listo.
- La corrida mensual (`--guardadas CARPETA`) compara las guardadas cuya ventana terminó en el mes evaluado y ya tiene ventas.
  Si las hay, el estado se decide con ellas y las reconstruidas quedan al lado, como referencia. Un lote nuevo en la carpeta
  pide calcular otra vez, aunque los datos no cambien.

**Cambio frente al primer diseño (12-dic):** el lote iba a salir de un comando corrido con `kubectl exec` dentro del pod.
Ese segundo proceso cargaría otra vez los modelos y las series de todos los pares (1,4 GiB medidos) junto al proceso que
sirve, en un pod con límite de 2 GiB en una máquina de 4 GiB. Por eso lo calcula el mismo proceso del servicio, como ya
hace la recomendación de transferencias.

| Medición en local (servicio recién arrancado) | Pico de memoria | Tiempo |
| --- | --- | --- |
| Arranque | 264 MiB | |
| Recomendación de transferencias (lo que ya existe) | 1.380 MiB | 21 s |
| Lote de las predicciones servidas, después | 1.607 MiB | 23,5 s |

### 4.4 Paso mensual en la máquina de tareas

En `scripts/tareas/corrida.sh`, un paso nuevo entre la bodega de prueba y la deriva, que reutiliza esa bodega antes de borrarla:

- baja de S3 los archivos de `predicciones/` cuya ventana termina dentro de los datos;
- corre el comando de la sección 4.2 con el código de producción, contra la bodega de prueba y el MLflow de la máquina;
- publica en CloudWatch, en el espacio de nombres `InventAIo/Tareas`, el número de ramas y estratos fuera de tolerancia (en cada corrida, el del último cálculo);
- suma al aviso por SNS una línea con el estado, sin cifras: «Calibración: dentro / fuera (acción registrada) / insuficiente / sin datos nuevos».

La alarma `calibracion` avisa al tema de avisos cuando hay uno o más fuera. `--simular-descalibracion` en `corrida.sh` la prueba igual que `--simular-deriva`.

### 4.5 Tarjeta (deseable)

- Servicio de pronóstico: `GET /api/calibracion`, de solo lectura. El primer pedido lanza el cálculo en segundo plano y
  responde «calculando»; después responde desde la memoria hasta que cambie la fecha del último dato, la de la foto o la
  huella de los modelos. Si falla, responde «error» y no reintenta con la misma versión hasta 15 minutos después.
  Comparte un candado con el lote: los dos leen las series de todos los pares y no deben correr a la vez.
- Core API: `GET /api/ml/calibracion`, solo para el gerente (403 a los demás), sin caché propia: la del servicio ya
  responde al instante.
- Web: tarjeta «Calibración del pronóstico» al final de Predicciones, solo para el gerente. Muestra la cobertura del mes
  evaluado por rama frente a su objetivo, con el semáforo en texto y color, los estratos en el límite o fuera, y la acción
  registrada. Mientras calcula, vuelve a consultar cada 10 s, hasta 5 minutos.
- Recorrido local (12-dic, servicio y Core API de la rama, web en Vite): el gerente ve la tarjeta en escritorio y en
  celular, sin desplazamiento horizontal; el primer cálculo tardó 91 s, con otra carga pesada en la misma máquina. El
  administrador de sucursal y el de bodega no la ven, la página no la pide y la API les responde 403 (12 de 12).

## 5. Cambios de infraestructura (los aplica el usuario con OpenTofu)

| Recurso | Cambio |
| --- | --- |
| Salida `rol_maquina` del módulo del ambiente (`infra/modulos/ambiente/salidas.tf`) | Nueva; no cambia ningún recurso de staging ni de producción |
| Política `inventaio-produccion-predicciones` (`infra/produccion/tareas.tf`) | Nueva, sobre el rol de la máquina de producción: escribir en `predicciones/*` del bucket de la bodega. Va aparte del módulo para no tocar el rol de staging |
| Política de la máquina de tareas (`infra/produccion/tareas.tf`) | Listar y leer `predicciones/*` del bucket de la bodega |
| Alarma `inventaio-produccion-calibracion` (`infra/produccion/tareas.tf`) | Métrica `CalibracionGruposFuera` (espacio `InventAIo/Tareas`), umbral 1, al tema de avisos. Los días sin dato mantienen el estado (`ignore`): avisa al salirse y al volver, no cada semana |

No se crean máquinas, bases ni buckets. En la corrida (`scripts/tareas/corrida.sh`), la bodega de prueba queda viva hasta
la calibración, y MLflow se arranca una sola vez para el reentrenamiento y la calibración.

## 6. Criterios de aceptación

| Criterio | Cómo se cumple |
| --- | --- |
| 1, proceso mensual por rama y estrato | Sección 4.4 en AWS y sección 4.2 a mano en local. Solo calcula cuando cambia el mes evaluado o el modelo |
| 2, run en MLflow con la versión de los datos | Experimento `INV-73-calibracion-pronostico`, con la fecha y la huella de las ventas y la huella del modelo |
| 3, aviso con la acción registrada | La alarma `calibracion` por SNS, la línea del resumen y la acción en el run y en `calibracion.json`. Probado con la descalibración simulada |
| 4, tarjeta (deseable) | Sección 4.5 |

## 7. Casos de prueba

| Caso | Entrada | Resultado esperado | Tipo |
| --- | --- | --- | --- |
| Dentro de tolerancia | Cobertura 0,90 con objetivo 0,893 | Sin aviso, «dentro» | Unitaria |
| Fuera de tolerancia | Cobertura 0,82 con 300 filas | Aviso con la acción registrada | Unitaria |
| Pocas filas | Cobertura 0,70 con 50 filas | Sin aviso, anotado como insuficiente | Unitaria |
| En el límite | Desvío de 0,04 con 300 filas | Sin aviso, «en el límite» | Unitaria |
| Orígenes del mes | Calendario fijo | Solo los orígenes cuya ventana termina en el mes | Unitaria |
| Sin datos nuevos | Run previo con las mismas versiones | No recalcula y devuelve el último resultado | Unitaria |
| Guardadas | Archivo fijo con ventanas cubiertas y sin cubrir | Solo compara las cubiertas | Unitaria |
| Reconstrucción | Bodega en memoria de las pruebas | Mismos límites que `pronosticar_lote` fila a fila | Unitaria |
| Corrida real | Septiembre de 2026 en la bodega local | Run en MLflow con cifras por rama y estrato | Integración |
| Descalibración simulada | La corrida con lo vendido multiplicado | Estado «fuera» y alarma en AWS | Integración |
| Tarjeta | Gerente y administrador | El gerente la ve; el administrador no la ve y la API le responde 403 | Componente y Playwright |

## 8. Plan

| Paso | Contenido | Cuándo |
| --- | --- | --- |
| 1 | Este documento, el módulo del cálculo, el comando y sus pruebas; corrida real en local con MLflow 5000 y medición del tiempo | 14 y 15-dic |
| 2 | Guardado semanal: `lote_servido`, el script, el temporizador y la comparación de guardadas | 15-dic |
| 3 | Paso mensual en la máquina de tareas, la alarma y los permisos de OpenTofu | 16-dic |
| 4 | Tarjeta: servicio, API y web, con Playwright en el stack local y en staging | 16 y 17-dic |
| 5 | Producción: el usuario aplica OpenTofu; con el código en producción, corrida forzada de la máquina de tareas, alarma simulada y primer guardado | Según la versión que decida el usuario |
| 6 | Cierre: casillas, comentario en Jira y decisiones en «Modelos y decisiones técnicas · parte 2» | 18-dic |

Cada paso va en su PR hacia `develop`, en este orden.

**Pendiente de decidir por el usuario:** el paso mensual en AWS y el guardado semanal necesitan que el código de INV-73 llegue a
producción. Si no llega antes del 18-dic, la historia se verifica en local y en staging, y la corrida en AWS queda como casilla para
cuando salga la versión.

## 9. Riesgos

| Riesgo | Mitigación |
| --- | --- |
| El cálculo de la tarjeta es pesado para el servicio (límite de 2 GiB en k3s) | Se mide en local; si pasa de 120 s, menos orígenes en los dos lados; corre en segundo plano y una sola vez por versión |
| Ventanas solapadas: filas correlacionadas | La regla es la misma del preregistro, que ya se usó así; se reportan filas y orígenes |
| El lote coincide con otra petición pesada (transferencias o compras) y el pod pasa de 2 GiB | El lote deja unos 400 MiB de margen solo; corre una vez por semana, a una hora fija. Dos recomendaciones a la vez ya tienen hoy el mismo riesgo |
| El temporizador del guardado corre con la máquina apagada | Recupera la corrida pendiente al encender, dentro del horario |
| Las predicciones guardadas son datos del negocio | Bucket privado y cifrado; nunca en el repositorio ni en los registros de Actions |
| Sin ventas nuevas, la comparación de guardadas no se ve en este sprint | Se prueba con casos fijos y se anota en la ficha |
