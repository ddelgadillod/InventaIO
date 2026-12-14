# INV-62 · Reentrenamiento programado de los modelos de pronóstico

**Fecha:** 18-nov-2026 · **Requerimientos:** `docs/INV-62-requerimientos.md` · **Protocolo de la receta:**
`notebooks/preregistro_receta_2026.json` (registrado antes de correr: commit `7ce78df`, run `preregistro_receta_v1` del experimento
`INV-62-reentrenamiento-nivel1`).

Los términos (origen, estrato, cuantil de negocio, cobertura, WAPE, intervalo de confianza del 95 %, purge) están definidos en
`docs/INV-63-requerimientos.md`. Los corchetes son el intervalo de confianza del 95 %, por bootstrap de productos.

## 1. Qué hace

Cada lunes a las 6:00, un temporizador de systemd de usuario en WSL corre `scripts/reentrenar.sh`:

1. **Arranca MLflow** si no corre. Si no responde, la corrida falla con código 2 y la unidad queda en «failed».
2. **Busca datos nuevos:** compara la fecha máxima y la huella de `fact_ventas.csv` con las de la última corrida terminada (las lee de
   MLflow). Si son iguales, registra «sin datos nuevos» y termina.
3. **Arma la matriz** con el catálogo vivo:
   - los pares de las sucursales modeladas cuyo producto está en el catálogo del DW;
   - orígenes cada 15 días hábiles;
   - estratos recalculados al corte;
   - la máscara de demanda censurada con la foto de inventario del DW.
4. **Aplica la regla de promoción.** En los últimos 12 orígenes, la receta se entrena en 3 cortes con purge y se compara con el modelo
   vigente sobre las mismas filas. Pasa si:
   - baja el costo con un intervalo por encima de 0;
   - no empeora el WAPE;
   - deja la cobertura a 0,05 o menos de 0,893 en la rama y en cada estrato con al menos 200 filas.
5. **Si pasa,** entrena el candidato con todos los datos y lo deja en una rama local `reentrenamiento/AAAAMMDD-HHMM` con `models/` y
   `SHA256SUMS` regenerados. Una persona hace el push y abre el PR; el CI comprueba las huellas.
6. **Si no pasa,** lo registra como «rechazado» y el vigente no cambia.

Cada corrida deja un run en MLflow (experimento `INV-62-reentrenamiento-nivel1`, etapa «corrida»). El run lleva la versión de los datos,
la receta, el estado (sin datos nuevos, rechazado, promovible o fallo) y las métricas de la regla por estrato. También queda un registro
en `~/.local/state/inventaio/reentrenamiento/` (se conservan los 12 últimos) y la salida en el journal.

## 2. Instalación, periodicidad y operación

```bash
# desde el repositorio (después de integrar, desde ~/InventaIO)
bash scripts/instalar_reentrenamiento.sh RUTA_DW        # instala y habilita el temporizador (lunes 6:00, Persistent=true)
systemctl --user list-timers inventaio-reentrenamiento.timer
systemctl --user start inventaio-reentrenamiento.service  # corrida inmediata, la misma que dispara el temporizador
systemctl --user status inventaio-reentrenamiento.service # «failed» si la corrida no terminó o MLflow no respondió
journalctl --user -u inventaio-reentrenamiento            # salida de las corridas
bash scripts/instalar_reentrenamiento.sh --quitar       # deshabilita y borra las unidades
```

- **Configuración** en `~/.config/inventaio/reentrenamiento.env`:
  - `REENTRENAMIENTO_DW`: el DW en CSV, la salida del ETL;
  - `REENTRENAMIENTO_REPO`: el repositorio de git;
  - `REENTRENAMIENTO_BASE`: la rama de la que salen el código, los modelos vigentes y la rama del candidato, por defecto
    `origin/develop`. Si es de un remoto, el script la trae de GitHub antes de empezar, y corre desde una copia temporal de
    esa rama, no desde lo que tenga abierto el repositorio (desde el 14-dic-2026: la rama develop local se había quedado
    44 commits atrás).
- **WSL apagado:** el temporizador corre solo con una sesión de WSL abierta, porque el usuario no tiene «linger». Con `Persistent=true`,
  la corrida pendiente se hace al volver a abrir WSL.
- **Datos nuevos:** la carga de los Excel de ventas sigue siendo manual (parser de ventas2, ETL con `ETL_SALIDA_DIR` y la foto que
  corresponda). Mientras no se cargue nada, el temporizador registra «sin datos nuevos».
- **Prueba del proceso de exportación:** `python notebooks/reentrenar_nivel1.py --dw … --repo … --exportar-sin-regla` exporta aunque el
  candidato no cumpla la regla. La rama es `reentrenamiento/prueba-…`, el estado es «prueba_exportacion» y la corrida no cuenta como la
  última. Nunca desde el temporizador.

## 3. Reversa al modelo anterior

Los modelos van dentro de la imagen del servicio de predicción, con sus huellas en `models/SHA256SUMS`.

- **En producción y staging:** revertir el commit del PR del candidato (`git revert -m 1 <merge>`) y desplegar la versión anterior
  (`scripts/desplegar_staging.sh --reversa` o el tag anterior).
- **En local:** `git checkout <commit-anterior> -- models/`, comprobar `cd models && sha256sum -c SHA256SUMS` y reiniciar el servicio
  (`docker compose restart ml-service`). El compose de desarrollo monta `./models`, así que el cambio rige al reiniciar.

## 4. Evaluación de la receta (preregistrada)

### 4.1 Features de calendario: no entran

La comparación es entre la receta vigente y la misma con las features de calendario y estacionalidad, las dos con la máscara de censura.
Se entrenó walk-forward con purge (run `evaluacion_receta`).

| Partición | Orígenes | Costo, con calendario frente a la vigente | WAPE, ídem | Cobertura con calendario |
|---|---|---|---|---|
| Temporada alta 2023-24 | 8 | +0,3 % [−1,0; +1,4] | +2,1 % [+1,5; +2,7] | 0,914 |
| Temporada alta 2024-25 | 8 | +3,3 % [+2,8; +3,8] | +2,3 % [+1,5; +3,0] | 0,904 |
| Temporada alta 2025-26 | 8 | +6,8 % [+5,1; +8,8] | +1,8 % [+1,2; +2,4] | 0,911 |
| Resto del año 2024 | 16 | +0,2 % [−0,8; +1,2] | +0,4 % [−0,2; +1,3] | 0,899 |
| Resto del año 2025 | 16 | +1,1 % [+0,6; +1,8] | +1,8 % [+1,1; +2,6] | 0,891 |
| Resto del año 2026 | 14 | +0,4 % [−0,3; +1,2] | +0,7 % [−0,1; +1,4] | 0,898 |

- **Regla preregistrada:** exige bajar el costo con intervalo por encima de 0 en las tres temporadas altas, no empeorarlo en el resto del
  año y cumplir WAPE y cobertura.
- **Lo que cumple:**
  - el resto del año, junto, no empeora: +0,6 % [+0,1; +1,1];
  - el WAPE y la cobertura cumplen;
  - dos temporadas altas ganan.
- **Lo que falla:** la temporada 2023-24 queda en +0,3 %, con un intervalo que cruza 0. Por eso **la receta sigue sin calendario** y
  `features.py` no cambia.
- **Lectura, sin decisión:**
  - la ganancia crece año a año (+0,3 %, +3,3 %, +6,8 %) y ninguna partición empeora;
  - la temporada que falla es la que tenía menos historia para la feature de «venta del año anterior», porque los datos empiezan en
    2022;
  - la confirmación prospectiva con las ventas de oct-2026 a ene-2027, preregistrada en el mismo protocolo, es la que puede cambiar
    esta decisión.
  - Adoptar el calendario ahora sería una excepción del equipo, que habría que declarar como tal.

### 4.2 Máscara de demanda censurada: entra, sin efecto medible

- **Alcance:** 577 eventos (pares con stock ≤ 0 en una foto y 15 días hábiles o más sin vender antes de ella) enmascaran 1.351 filas de
  523.976 (0,26 %).
- **Efecto sobre el costo en las filas que no enmascara:** −0,02 % [−0,17; +0,13].
- **Por qué entra:** por decisión del usuario, como protección. La corrección de fondo exige inventario diario o el registro de entradas.

### 4.3 Calibración adaptativa para la cabeza: no mejora (solo se reporta)

Simulación sobre las predicciones del holdout de 2026, rama intermitente, 18 orígenes (run `simulacion_calibracion`):

| Estrato | Cobertura: fijo (vigente) | Deslizante, 6 orígenes | Adaptativo, Gibbs y Candès | Costo, deslizante frente a fijo | Costo, adaptativo frente a fijo |
|---|---|---|---|---|---|
| Cabeza | 0,877 | 0,874 | 0,883 | −0,5 % [−2,0; +1,1] | −1,4 % [−2,9; −0,2] |
| Medio | 0,900 | 0,880 | 0,886 | −0,2 % [−0,6; +0,2] | −0,4 % [−0,9; −0,04] |
| Cola | 0,902 | 0,904 | 0,904 | −0,03 % [−0,05; 0,00] | −0,03 % [−0,05; 0,00] |
| Rama completa | 0,901 | 0,899 | 0,900 | −0,2 % [−0,6; +0,2] | −0,6 % [−0,9; −0,2] |

- El ajuste adaptativo sube algo la cobertura de la cabeza, pero empeora el costo, con un intervalo entero por debajo de 0.
- El deslizante no ayuda.
- El ajuste fijo vigente queda como el mejor de los tres.

## 5. Verificación de punta a punta (18-nov-2026)

Con el temporizador instalado (próxima corrida programada: lunes 23-nov a las 6:00), la unidad se disparó a mano. Es la misma que lanza
el temporizador, contra el DW de operación al 30-sep-2026 (catálogo vivo, 4.619 productos).

| Prueba | Resultado |
|---|---|
| Falla visible | La primera vez, un error del script (la limpieza de registros con `pipefail`) dejó la unidad en «failed» con código 2. Se corrigió en `f39695d` |
| Corrida completa | 9 min 18 s, código 0. Estado **«rechazado»**: frente al vigente, el costo queda en +0,05 % [−0,56; +0,69] (el intervalo cruza 0, no cumple), el WAPE mejora 1,5 % y la cobertura cumple. Es lo esperado: reentrenar la receta vigente con datos más recientes no demuestra mejora |
| Sin datos nuevos | La segunda corrida registra «sin datos nuevos» en 2 s, sin entrenar |
| Exportación del candidato | Con `--exportar-sin-regla` se creó la rama local `reentrenamiento/prueba-20261118-0951`: tres paquetes, metadatos y `SHA256SUMS`. `sha256sum -c` pasa y en MLflow quedó como «prueba_exportacion» |
| Reversa | En un contenedor aparte del servicio de predicción (puerto 8011, sin tocar el stack), el servicio carga el candidato y pronostica con «entrenado el 2026-11-18». Con los modelos vigentes, las huellas pasan y vuelve a «entrenado el 2026-09-25» |

**Ajustes tras la prueba:**

- los estratos del paquete se guardan como texto de Python, porque con texto de numpy los paquetes de las ramas suaves pasaban de 308 KB a
  770 KB;
- el commit y la salida en pantalla de una prueba de exportación la nombran como tal.

**Pruebas automáticas:** 43 en `notebooks/tests` (las de INV-63 más 14 del reentrenamiento), con 100 % de cobertura de los tres módulos de
funciones. Los módulos del orquestador que entrenan con datos reales se ejercitan en la corrida de punta a punta.

## 6. Pronóstico al día presente

**Problema.** Las ventas llegan por cargas, no a diario: hoy (18-nov-2026) el último dato es del 30-sep-2026. Antes, el servicio
pronosticaba los 15 días hábiles siguientes al último dato, es decir, una ventana que ya pasó. El usuario pidió que el pronóstico parta de
hoy con el historial disponible, en todo el sistema: el pronóstico, Vera, los traslados y las compras.

**Comportamiento.**

- **Fecha de operación:** la fecha de hoy en Bogotá. La variable de entorno `FECHA_OPERACION` (AAAA-MM-DD) la fija para demostraciones y
  pruebas. Nunca es anterior al último dato.
- **Ventana del pronóstico:** los 15 días hábiles que siguen a la fecha de operación. Después del último dato, los días hábiles salen de
  la tabla de fechas de la bodega, sin los cierres programados. Hoy la ventana va del 19-nov al 3-dic-2026.
- **Features:** se calculan con el historial hasta el último dato; solo el factor de calendario se calcula sobre la ventana desplazada.
- **Aviso:** cada respuesta trae la fecha de los datos, la fecha de operación, la ventana y los días hábiles sin datos (hoy, 49). La
  pantalla de predicciones lo dice: «El pronóstico cubre del X al Y: antes hay N días hábiles sin datos de ventas».
- **Traslados y compras:** la llegada de los traslados y el calendario de pedidos parten de la fecha de operación. La API principal
  devuelve también la fecha de operación, los días hábiles sin datos y el aviso de fuera de lo medido (en traslados, además, la ventana). El stock sigue siendo
  el de la última foto de inventario (30-sep-2026): es una limitación declarada, porque no hay una foto más reciente.
- **Fuera de lo medido:** la medición llega a 90 días hábiles sin datos. Si se pasa (con los datos al 30-sep-2026, desde el 30-dic-2026),
  el servicio sigue pronosticando, pero la respuesta trae `fuera_de_lo_medido` en verdadero, y la pantalla de predicciones y Vera piden
  cargar las ventas recientes. Decisión del usuario del 18-nov.
- **Con fecha de corte:** si la solicitud trae `fecha_corte` (evaluaciones y respaldos), se pronostica desde esa fecha, como antes.
- **Caché:** la API principal guarda los pronósticos 6 horas, así que el cambio de día se refleja en la primera consulta después de esa
  ventana.

**Medición del desfase (preregistrada en `notebooks/preregistro_desfase_2026.json`).** Con las ventas de 2026 se simuló pronosticar con N
días hábiles sin datos: features al día del último dato y ventana N días después. Para cada desfase se estimó un ajuste de calibración por
rama y estrato (orígenes de enero a abril) y se evaluó en los de mayo a julio. La regla: el ajuste entra solo si sin él alguna rama queda a
más de 0,05 de su cobertura objetivo y con él todas quedan dentro.

Cobertura del cuantil de negocio en la evaluación (objetivo 0,893 en las dos ramas de no perecederos y 0,167 en la de perecederos):

| Días hábiles sin datos | Intermitente | Suave no perecedera | Suave perecedera | WAPE de la mediana (intermitente) |
|---|---|---|---|---|
| 0 | 0,896 | 0,912 | 0,190 | 0,41 |
| 15 | 0,893 | 0,908 | 0,195 | 0,43 |
| 30 | 0,885 | 0,881 | 0,184 | 0,43 |
| 45 | 0,875 | 0,900 | 0,201 | 0,44 |
| 60 | 0,871 | 0,908 | 0,201 | 0,44 |
| 75 | 0,868 | 0,922 | 0,214 | 0,45 |
| 90 | 0,869 | 0,914 | 0,216 | 0,47 |

**Resultado: no entra ningún ajuste.** Hasta 90 días hábiles sin datos, todas las ramas siguen a menos de 0,05 de su objetivo; la
intermitente baja de 0,896 a 0,869 y la precisión de la mediana empeora de 0,41 a 0,44 con el desfase de hoy. Por eso el servicio no ajusta
la calibración y solo avisa los días sin datos. Las filas evaluadas son 42.581 hasta 60 días y menos después, porque la ventana desplazada
se sale de los datos. Run de MLflow `medicion_desfase` (`6b78e301…`) en el experimento «INV-62-reentrenamiento-nivel1»; script
`notebooks/19_desfase_pronostico.py`.

**Pruebas:** 10 pruebas nuevas en `ml_service/tests/test_operacion.py` (fecha de operación, días hábiles sin datos con cierres, ventana,
pronóstico con y sin desfase y con fecha de corte, traslados, compras y salud), y pruebas de la gráfica y del aviso en el frontend. Se
verificó de punta a punta con la imagen del servicio y los datos al 30-sep-2026: ventana del 19-nov al 3-dic, 49 días sin datos; pedido
quincenal el 2-dic y semanal el 24-nov.
