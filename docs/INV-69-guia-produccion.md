# Producción (INV-69): guía de operación

Producción corre con la misma receta de staging: k3s en una EC2, la web en S3 con CloudFront y el despliegue por Session Manager con humo y vuelta atrás. Le suma:
- **la bodega en RDS**, con copias de 7 días, restauración a un punto en el tiempo y una copia semanal en S3;
- **el despliegue por etiqueta con aprobación**;
- **un chequeo de salud** que avisa por correo.

La infraestructura se crea con `infra/README.md`, en la sección «Producción». Esta guía sigue desde ahí.

**Costo estimado:** ~US$36 a 38 al mes, con la máquina de tareas y el horario de la máquina.

| Dónde | Qué |
| --- | --- |
| La máquina | `inventaio-produccion-k3s`. Se enciende de lunes a sábado a las 13:00 y se apaga todos los días a las 21:00, hora de Bogotá; fuera de ese horario se enciende a mano desde la consola de EC2. Se entra por Session Manager como `ec2-user`: `sudo -iu ec2-user` |
| La base | RDS `inventaio-produccion`, PostgreSQL 16, sin acceso público. Las aplicaciones llegan por el Service `postgres` |
| Los secretos | Parameter Store, en `/inventaio/produccion/`. Nunca van en el repositorio, en el chat ni en Jira |
| Las claves de las personas | Un archivo privado en el equipo de quien opera, `~/.config/inventaio/claves-produccion.json`, con la forma `{correo: clave}` |

## 1. Primer despliegue (una sola vez)

**Antes:** la infraestructura aplicada, con los pasos 1 a 8 de `infra/README.md`, y este PR integrado en `develop`.

0. **El chequeo de salud, solo si la máquina se preparó antes del 10-dic-2026.** El temporizador `inventaio-salud` llegó después de su primer arranque. En la máquina:
   ```bash
   sudo -u ec2-user git -C /opt/inventaio/repo pull --ff-only --quiet
   sudo install -m 644 /opt/inventaio/repo/despliegue/systemd/inventaio-salud.{service,timer} /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now inventaio-salud.timer
   systemctl list-timers inventaio-salud.timer
   ```
   Hasta el primer despliegue, `journalctl -u inventaio-salud` muestra que `/api/health` no responde y la alarma de salud sigue en ALARM: es lo esperado.
1. **La aplicación, sin humo.** Todavía no hay bodega ni usuarios, así que va con el tag del último commit de `develop`, cuyas imágenes ya están en GHCR. En la máquina:
   ```bash
   bash /opt/inventaio/repo/scripts/desplegar.sh sha-<7 caracteres> --primera-vez
   ```
   La migración crea el esquema en la RDS vacía.
2. **La bodega.** Se repone la de staging, con los datos al 30-sep-2026. Es la del volcado `20261125-2312`, la recarga sin IVA de INV-82 (26-nov), no la del traslado `traslado-…`, que es anterior. Solo viaja `dw`: los usuarios de producción son otros.
   - En CloudShell, se copian sus tres archivos a `produccion-inicial`, la carpeta que leen la restauración y la máquina de tareas. El bucket sale del archivo privado:
     ```bash
     B=$(grep bucket_volcados ~/InventaIO/infra/produccion/privado.auto.tfvars | cut -d'"' -f2)
     for f in dw.dump dw.dump.sha256 huella.txt; do aws s3 cp --only-show-errors "s3://$B/volcados/20261125-2312/$f" "s3://$B/volcados/produccion-inicial/$f"; done
     ```
   - En la máquina se restaura y se valida. La huella debe coincidir; después se reinician el Core API y el servicio de pronóstico:
     ```bash
     bash /opt/inventaio/versiones/$(cat /opt/inventaio/estado/actual)/scripts/bd/restaurar_staging.sh produccion-inicial
     ```
3. **Los usuarios.** En la máquina:
   ```bash
   kubectl exec -n inventaio deploy/api -- python -m scripts.seed_usuarios --nube
   ```
   Crea los cinco usuarios con claves aleatorias y las muestra una sola vez. Se copian al archivo privado `claves-produccion.json`.
4. **La cuenta de humo.** Es la del gerente, que el humo de cada despliegue usa para entrar. En CloudShell:
   ```bash
   read -r -p "Correo: " e; read -r -s -p "Clave: " c; echo
   aws ssm put-parameter --name /inventaio/produccion/humo-email --type SecureString --value "$e" --overwrite >/dev/null
   aws ssm put-parameter --name /inventaio/produccion/humo-clave --type SecureString --value "$c" --overwrite >/dev/null
   unset e c
   ```
5. **La primera versión, con aprobación.** En GitHub → Releases → Draft a new release:
   - etiqueta `v4.0.0-rc.1` sobre `develop`;
   - marcada como «pre-release».

   «Imágenes» publica las imágenes, y «Desplegar producción» espera la aprobación: en esa corrida, «Review deployments» → `produccion` → «Approve and deploy». Corre el humo y, si falla, vuelve solo al tag anterior. Como el bucket de la web todavía está vacío, el flujo la publica antes del despliegue («Web inicial, si falta»): la prueba de humo pide «/». Las demás versiones la publican después de un despliegue exitoso.
6. **La verificación** (casilla 8 de la definición de hecho), desde el repositorio en el equipo de quien opera. Pasa el humo, Vera con la guía y la aplicación instalable sin conexión (`docs/VERIFICACION-PRODUCCION.md`):
   ```bash
   python3 scripts/verificar_produccion.py <url_publica> --claves ~/.config/inventaio/claves-produccion.json \
       --version 4.0.0 --commit <7 caracteres> --python-navegador <python con playwright>
   ```

## 2. Cada versión

- **Una versión nueva** es una etiqueta `vX.Y.Z` sobre `main`, después del PR de la release. Se aprueba en «Review deployments», como en el paso 5.
- **Solo en horario.** Con la máquina apagada, el despliegue falla sin tocar nada y la web no se publica. Se enciende la máquina y se vuelve a correr el flujo.
- **Si el humo falla**, el despliegue vuelve solo al tag anterior y la corrida queda en rojo.
- **Vuelta atrás a mano**, en la máquina:
  ```bash
  bash /opt/inventaio/repo/scripts/desplegar.sh --reversa
  ```
  Vuelve al tag anterior y corre el humo.
- **La salida completa** de cada despliegue queda en Session Manager → Run Command → historial. El registro público de GitHub solo muestra el resultado.

**Antes de la primera versión con INV-37** (historial de conversaciones con Vera), en CloudShell:
- **El responsable del aviso de privacidad**, en los dos ambientes. Son datos personales, así que no van al repositorio; `desplegar.sh` los pasa a la aplicación. Sin ellos, el aviso dice «pendiente».
  ```bash
  for amb in staging produccion; do
    aws ssm put-parameter --region us-east-2 --type String --name /inventaio/$amb/responsable-nombre --value '<nombre>'
    aws ssm put-parameter --region us-east-2 --type String --name /inventaio/$amb/responsable-correo --value '<correo>'
  done
  ```
- **Las reglas de vencimiento del bucket de volcados** (`infra/produccion/bd.tf`). El bucket no lo crea OpenTofu y el recurso reemplaza las reglas que tenga, así que define todas, también la que se creó a mano en INV-34 (todo `volcados/` a los 30 días), que habría borrado la copia inicial de producción hacia el 9-ene-2027. Desde el 18-dic:
  - `volcados/produccion-semanal-`: 90 días (INV-37: llevan el historial de Vera);
  - los volcados de staging (las carpetas con fecha `AAAAMMDD-HHMM`, `traslado-…` y `staging-semanal-…`): 30 días;
  - `volcados/produccion-inicial/`: no vence, porque de ahí restaura la máquina de tareas su bodega de prueba.

  Para ver las reglas vigentes: `aws s3api get-bucket-lifecycle-configuration --bucket <bucket>`.

## 3. Copias y restauración

| Copia | Dónde | Cuánto dura | Cómo se repone |
| --- | --- | --- | --- |
| Automática de RDS | RDS, cada día de 2:00 a 2:30 | 7 días, a cualquier minuto | Restauración a un punto en el tiempo, a una instancia nueva |
| Semanal | `s3://<bucket>/volcados/produccion-semanal-<fecha>/`, cifrada; dw y app | 90 días (INV-37: el app lleva el historial de Vera) | `restaurar_staging.sh --recargar produccion-semanal-<fecha>`, en la máquina |
| Disco de la máquina | Instantánea diaria a las 22:30 | 7 días | Una máquina nueva desde la instantánea |

**La copia semanal** la hace `scripts/bd/copia_semanal.sh` los domingos a las 3:00 de Bogotá, con el temporizador que instala el primer arranque. Con el horario, la máquina está apagada a esa hora y la copia corre al encender el lunes, porque el temporizador recupera las corridas perdidas.
- Próxima corrida: `systemctl list-timers inventaio-copia-semanal.timer`.
- Qué hizo: `journalctl -u inventaio-copia-semanal`.
- A mano: `bash /opt/inventaio/repo/scripts/bd/copia_semanal.sh`.

**El guardado de las predicciones servidas** (INV-73) lo hace `scripts/guardar_predicciones.sh` los lunes a las 13:10 de Bogotá, recién encendida producción. A esa hora el proceso del servicio de pronóstico está fresco: el lote llega a 1,6 GiB y, sumado a lo que dejan en el mismo proceso la tarjeta de calibración, las compras o los traslados, pasa el límite de 2 GiB del pod (el 14-dic-2026 murió por memoria; hasta ese día corría a las 14:00). Pide al servicio de pronóstico el lote de lo que sirve ese día y lo sube cifrado a `predicciones/` del bucket de la bodega, para que la corrida mensual de la calibración lo compare con lo vendido cuando lleguen las ventas. En una máquina preparada antes de INV-73, el temporizador se instala volviendo a correr `despliegue/preparar_k3s.sh` (sección del primer arranque) o a mano: `sudo install -m 644 /opt/inventaio/repo/despliegue/systemd/inventaio-predicciones.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now inventaio-predicciones.timer`.
- Próxima corrida: `systemctl list-timers inventaio-predicciones.timer`.
- Para cambiar el horario en una máquina ya preparada, después del `git pull` del repositorio: `sudo install -m 644 /opt/inventaio/repo/despliegue/systemd/inventaio-predicciones.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl restart inventaio-predicciones.timer`.
- A mano, mejor con el proceso recién arrancado: `sudo kubectl rollout restart -n inventaio deployment/ml-service` antes del script, si ya se pidieron la tarjeta, compras o traslados.
- Qué hizo: `journalctl -u inventaio-predicciones`.
- A mano: `bash /opt/inventaio/repo/scripts/guardar_predicciones.sh`.
- Necesita el permiso de escritura en `predicciones/` del rol de la máquina (infra, paso 3 de INV-73).
- Si la máquina se creó antes de este PR, el temporizador se instala así (es idempotente):
  ```bash
  git -C /opt/inventaio/repo pull --ff-only
  sudo AMBIENTE=produccion bash /opt/inventaio/repo/despliegue/preparar_k3s.sh
  ```

**El resumen diario de alertas por push** (INV-71) lo envía `scripts/push_resumen.sh` de lunes a sábado a las 13:15 de Bogotá, cuando producción acaba de encender. Corre `python -m push.resumen` en el pod del Core API: a cada persona con las notificaciones activas y alertas críticas en su alcance le llega «Tienes N alertas críticas en …»; sin críticas, no se envía nada. La clave VAPID la genera el primer despliegue de una versión con INV-71 y la guarda en `/inventaio/produccion/vapid-privada`; no hay que crearla a mano. El temporizador se instala como el del lote: con `preparar_k3s.sh` (las mismas dos líneas de arriba) o a mano: `git -C /opt/inventaio/repo pull --ff-only && sudo install -m 644 /opt/inventaio/repo/despliegue/systemd/inventaio-push-resumen.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now inventaio-push-resumen.timer`.
- Próxima corrida: `systemctl list-timers inventaio-push-resumen.timer`.
- Qué hizo: `journalctl -u inventaio-push-resumen` (solo conteos, nunca el texto).
- A mano, con la versión desplegada (también en staging, donde no hay temporizador; en domingo, con `--forzar`). La lectura del tag va dentro de las comillas simples, porque `estado/` solo la lee ec2-user:
  ```bash
  sudo -u ec2-user env HOME=/home/ec2-user bash -c 'bash /opt/inventaio/versiones/$(cat /opt/inventaio/estado/actual)/scripts/push_resumen.sh --forzar'
  ```

**Probar la restauración** (caso de prueba «Restauración»). Se restaura la RDS en una instancia aparte y se comparan las huellas. Cuesta unos centavos por hora.

1. **La copia**, en CloudShell. Tarda unos 15 minutos:
   ```bash
   SG=$(aws ec2 describe-security-groups --filters Name=group-name,Values=inventaio-produccion-bd --query 'SecurityGroups[0].GroupId' --output text)
   aws rds restore-db-instance-to-point-in-time --source-db-instance-identifier inventaio-produccion \
       --target-db-instance-identifier inventaio-prueba-restauracion --use-latest-restorable-time \
       --db-instance-class db.t4g.micro --db-subnet-group-name inventaio-produccion --vpc-security-group-ids "$SG" \
       --no-publicly-accessible --no-multi-az --tags Key=Proyecto,Value=inventaio >/dev/null
   aws rds wait db-instance-available --db-instance-identifier inventaio-prueba-restauracion
   aws rds describe-db-instances --db-instance-identifier inventaio-prueba-restauracion --query 'DBInstances[0].Endpoint.Address' --output text
   ```
2. **La comparación**, en la máquina, con ese endpoint. Pasa si las huellas coinciden; no escribe en ninguna de las dos bases:
   ```bash
   bash /opt/inventaio/repo/scripts/bd/probar_restauracion.sh <endpoint>
   ```
3. **El borrado de la copia**, en CloudShell:
   ```bash
   aws rds delete-db-instance --db-instance-identifier inventaio-prueba-restauracion --skip-final-snapshot >/dev/null
   ```

## 4. Alarmas

Todas avisan al correo de los avisos, salvo el presupuesto, que avisa directo.

- **La máquina:** chequeo del sistema (AWS la recupera), chequeo de la instancia (la reinicia), CPU, créditos cobrados, memoria y disco.
- **La RDS:** menos de 2 GB libres, CPU por encima del 80 % y memoria baja.
- **La salud:** `/api/health` no responde por CloudFront durante 3 minutos, o la máquina deja de reportarlo. Lo pide la propia máquina cada minuto (`scripts/salud_publica.sh`, temporizador `inventaio-salud`). Para ver sus fallas: `journalctl -u inventaio-salud`.
  - **Fuera del horario** la alarma queda en silencio: a las 21:00 se le quitan las acciones y a las 13:20 se le devuelven (`salud.tf`). Si al encender algo falla, la alarma ya está en ALARM y no avisa: conviene una mirada a `/api/health` al empezar el día.
- **El presupuesto:** `inventaio-mensual`, al 50, 80 y 100 % del gasto y al 100 % del pronóstico.

**Probar la alarma de salud** (caso de prueba «Alarma»). Se hace fuera del horario de uso, porque las personas ven errores mientras dura:
```bash
kubectl scale -n inventaio deploy/api --replicas=0
# en unos 3 a 5 minutos llega el correo de ALARM
kubectl scale -n inventaio deploy/api --replicas=1
# y después, el de OK
```

## 5. Rotación de claves

| Clave | Cómo se cambia | Efecto |
| --- | --- | --- |
| La de una persona | «Cambiar contraseña», en la aplicación | Ninguno para las demás |
| Las de las cinco cuentas | `seed_usuarios --nube` otra vez, como en el paso 3 | Restablece las cinco: hay que repartirlas de nuevo |
| La cuenta de humo | Después de cambiar la del gerente, el paso 4 otra vez | Sin eso, el humo del próximo despliegue falla |
| La de la base | `bash despliegue/aws/tofu.sh produccion apply -replace=random_password.postgres` en CloudShell, y enseguida `bash /opt/inventaio/repo/scripts/desplegar.sh $(cat /opt/inventaio/estado/actual)` en la máquina | Cambia la RDS y Parameter Store a la vez. Entre los dos pasos, la aplicación no llega a la base (1 a 2 minutos) |
| La del token de sesión | `aws ssm put-parameter --name /inventaio/produccion/jwt-secret-key --type SecureString --overwrite --value "$(openssl rand -hex 32)"`, y el mismo despliegue del tag actual | Todas las sesiones se cierran |
| La del origen | `bash despliegue/aws/tofu.sh produccion apply -replace=module.ambiente.random_password.origen`, y el mismo despliegue | Entre los dos pasos, CloudFront recibe 403 del origen |

La clave de la base la genera OpenTofu, y su estado está cifrado en S3. No se cambia a mano en la consola de RDS: el siguiente `apply` la devolvería.

## 6. La máquina de tareas (MLOps)

Es la parte de MLOps de la propuesta de la Actividad 15 del Taller 3. Se sumó a INV-69 el 4-dic, sin cambiar los puntos (tareas 10 a 15).

- **La máquina:** `inventaio-produccion-tareas`, una t3.medium. El reentrenamiento llega a 1,74 GiB, así que la t3.small no alcanza.
- **El horario:** EventBridge la enciende los lunes a las 6:00 de Bogotá; corre `scripts/tareas/corrida.sh` y se apaga sola.
- **La red:** va en una subred pública sin puertos de entrada, con S3 por el punto de acceso gratuito de la VPC. No hay NAT.
- **La base:** nunca escribe en la RDS.
- **Costo:** unos US$2 al mes.

| Paso | Qué hace | Pasa si |
| --- | --- | --- |
| 1. Versión | Saca el código del tag desplegado en producción | — |
| 2. Entrada | Baja `entrada/` del bucket de las tareas | Están `ventas.csv`, `sucursales.csv`, `inventario.xlsx` y `entrada.json` |
| 3. ETL | Corre la cadena completa de `etl_real` | Sus 15 archivos son iguales a la referencia (`scripts/tareas/referencia/`) |
| 4. Bodega de prueba | Carga el resultado en un PostgreSQL temporal de la máquina | Su huella coincide con la de producción. No se compara H6, que suma las filas con sus claves internas |
| 5. Reentrenamiento | `reentrenar_nivel1.py` con la regla vigente, con MLflow en la máquina (artefactos en S3) | Termina. Si un candidato pasa la regla, queda en `candidatos/<fecha>/` y una persona abre el PR |
| 5b. Calibración (INV-73) | La cobertura del pronóstico por rama y estrato en el último mes con ventas (`python -m prediccion.calibracion`, código de producción), contra la bodega de prueba y con los lotes de `predicciones/`. Solo calcula cuando cambian los datos, el modelo o los lotes | Publica en CloudWatch los grupos fuera de ±0,05; la alarma `inventaio-produccion-calibracion` avisa con uno o más. La acción registrada está en `calibracion.json` |
| 6. Deriva | PSI de 5 variables entre las últimas 8 semanas y las 52 anteriores | Publica en CloudWatch; la alarma avisa por encima de 0,25 |
| 7. Resumen | `resultados/<fecha>/` y un correo con los estados | — |

**La prueba con los datos ya cargados** (criterio 8 de INV-69). No llegan datos nuevos, así que se usan los que generaron la bodega del 30-sep. En local, el 9-dic, esa cadena reprodujo los 15 archivos byte a byte, en 5 minutos.

1. **En la consola de S3**, en el bucket `bucket_tareas` (salida de OpenTofu), carpeta `entrada/`, se suben cuatro archivos, con estos nombres:
   - `ventas.csv`: el `ventas_tidy` de la operación, el de INV-82;
   - `sucursales.csv`: `terminal_sucursal.csv`;
   - `inventario.xlsx`: la foto del 30-sep-2026;
   - `entrada.json`: `scripts/tareas/entrada-2026-09-30.json`.
2. **La corrida, a mano:** EC2 → `inventaio-produccion-tareas` → Iniciar. En unos 30 minutos se apaga sola, y llega el correo con el resumen. Para seguirla: Session Manager → `journalctl -fu inventaio-tareas`.
3. **El resultado esperado:**
   - ETL igual, con 15 de 15 archivos;
   - bodega de prueba igual;
   - reentrenamiento «rechazado», con la misma regla que la corrida local del 18-nov;
   - deriva estable.
4. **La alarma de deriva:** se repite la corrida con la deriva simulada (las unidades × 1,6). Debe llegar el correo de la alarma `inventaio-produccion-deriva`. En Session Manager:
   ```bash
   sudo -iu ec2-user
   touch /opt/inventaio/tareas/no-apagar
   bash /opt/inventaio/repo/scripts/tareas/corrida.sh --simular-deriva 1.6 --sin-reentrenar
   rm /opt/inventaio/tareas/no-apagar && sudo systemctl poweroff
   ```

5. **La alarma de la calibración** (INV-73): igual que la de deriva, con lo vendido multiplicado por 3 para que el pronóstico quede corto. Debe llegar el correo de `inventaio-produccion-calibracion`. La corrida siguiente publica el resultado real.
   ```bash
   sudo -iu ec2-user
   touch /opt/inventaio/tareas/no-apagar
   bash /opt/inventaio/repo/scripts/tareas/corrida.sh --simular-descalibracion 3 --sin-reentrenar
   rm /opt/inventaio/tareas/no-apagar && sudo systemctl poweroff
   ```
   La alarma no repite el aviso cada semana: los días sin dato mantienen su estado. Si el mes evaluado sale fuera de tolerancia con los datos reales, queda en alarma hasta que una corrida publique cero grupos fuera.

**El validador de la entrada** (`scripts/tareas/validar_entrada.py`, una Lambda: `infra/produccion/validador.tf`) revisa los cuatro archivos el día que se suben, sin esperar al lunes.
- **Cuándo corre:** lo dispara cada archivo que llega a `entrada/`. Valida una sola vez, cuando ya están los cuatro y el evento es del último que llegó.
- **Qué revisa:**
  - que `entrada.json` traiga la fecha del inventario;
  - que `sucursales.csv` no tenga terminales vacíos ni repetidos;
  - que `inventario.xlsx` tenga la hoja «Hoja1» con su encabezado en la fila 4;
  - que `ventas.csv` tenga las columnas que usa el ETL, fechas legibles y montos numéricos.
- **Errores y avisos:** son errores lo que haría fallar el ETL o lo dejaría con datos equivocados. Son avisos lo que el ETL descarta solo, las ventas posteriores a la foto del inventario y los terminales sin sucursal.
- **El resultado:** queda en `validacion/<fecha>.json` y `validacion/ultima.json`, y llega por correo («InventAI/o: entrada validada» o «… con errores»). Trae la misma huella de la entrada que la corrida, para cruzar los dos correos.
- **Sus registros:** CloudWatch → `/aws/lambda/inventaio-produccion-validador`.
- **En local:** `python scripts/tareas/validar_entrada.py <carpeta con los cuatro archivos>`.

**MLflow** vive en la máquina de tareas. Para verlo:
- se enciende la máquina con `no-apagar`, como arriba;
- desde CloudShell, se abre el túnel:
  ```bash
  aws ssm start-session --target <instancia_tareas> --document-name AWS-StartPortForwardingSession \
      --parameters portNumber=5000,localPortNumber=5000
  ```
- en la máquina, `/opt/inventaio/tareas/venv/bin/mlflow ui --backend-store-uri sqlite:////opt/inventaio/tareas/mlflow/mlflow.db --port 5000`.

El registro se copia a S3 después de cada corrida (`mlflow/registro/`), y los artefactos viven en `mlflow/artefactos/`.

**Apagar el horario:** `bash despliegue/aws/tofu.sh produccion apply -var tareas_activas=false`.

## 7. Qué cubre cada criterio de INV-69

| Criterio | Cómo se cumple |
| --- | --- |
| 1. Base en RDS, esquema por migraciones y bodega validada por su huella | `infra/produccion/bd.tf`, la migración de cada despliegue y el paso 2 |
| 2. Copias en S3 con una restauración probada | La copia semanal y la prueba de restauración (sección 3) |
| 3. HTTPS y HTTP que redirige | CloudFront con su certificado, `redirect-to-https` y HSTS; el origen con Let's Encrypt |
| 4. Despliegue por etiqueta con aprobación y reversa probada | El paso 5 y la vuelta atrás de la sección 2 |
| 5. Alarmas y presupuesto | La sección 4 |
| 6. Humo y casos críticos en producción | El humo de cada despliegue y `verificar_produccion.py` (paso 6) |
| 7. (S) Recargar la bodega conserva los usuarios | `restaurar_staging.sh --recargar`, que usa `recargar.sh` (INV-82, probado en el CI) |
| 8. (S) La máquina de tareas reproduce el ETL y el reentrenamiento, y la alarma de deriva avisa | La sección 6, con el validador de la entrada en Lambda |
