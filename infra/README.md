# Infraestructura en AWS (OpenTofu)

La infraestructura del plan de staging en k3s con servicios serverless (`docs/INFRA-k3s-serverless-requerimientos.md`, fase 4). Se aplica desde AWS CloudShell con `despliegue/aws/tofu.sh`, sin llaves de AWS fuera de la cuenta (P11). El CI solo corre `tofu fmt` y `tofu validate`, sin credenciales (job «Infraestructura (OpenTofu)»).

```
infra/
├── modulos/ambiente/   lo de un ambiente; producción lo reutiliza en la fase 6
│   ├── maquina.tf      rol de la máquina, grupos de seguridad, EC2 con IMDSv2 de dos saltos, IP elástica
│   ├── web.tf          bucket privado, CloudFront (/* → S3, /api/* → la máquina), cabeceras de seguridad, secreto de origen
│   ├── parametros.tf   /inventaio/<ambiente>/origen-secreto, dominio-origen y url-publica
│   ├── monitoreo.tf    tema de SNS con el correo y seis alarmas de la máquina
│   ├── horario.tf      encendido y apagado con EventBridge Scheduler
│   ├── copias.tf       instantánea diaria del disco con Data Lifecycle Manager
│   ├── github.tf       permiso del rol de GitHub para publicar la web e invalidar CloudFront
│   └── arranque.sh.tftpl  primer arranque: clona el repositorio y corre despliegue/preparar_k3s.sh
├── staging/            el ambiente: backend, proveedores, variables e importación del rol existente
└── produccion/         el mismo módulo, siempre encendido, más la bodega en RDS (bd.tf) y el chequeo de salud (salud.tf)
```

| Pieza | Qué queda |
| --- | --- |
| Máquina | `inventaio-staging-k3s`, t3.medium con Amazon Linux 2023, 30 GB gp3 cifrado, IMDSv2 con dos saltos (H21), sin el 22 ni el 6443 abiertos. El primer arranque instala k3s fijado por versión y SHA-256, el swap y el agente de CloudWatch |
| Entrada | El 443 solo desde la lista de CloudFront y el 80 abierto para el desafío de Let's Encrypt |
| Web | CloudFront con su nombre (`dxxxx.cloudfront.net`) mientras llega el dominio (P6). La CSP y HSTS salen de `frontend/nginx/cabeceras-seguridad.conf` |
| Rol de la máquina | `inventaio-staging-ec2`, el que ya existía: se adopta con bloques `import` y gana Parameter Store, el agente de CloudWatch y la escritura en `volcados/` |
| Avisos | Correo para el fallo del sistema (la recupera), el de la instancia (la reinicia), CPU, créditos de CPU, memoria y disco |
| Horario | Encendido de lunes a viernes a las 14:00 y apagado todos los días a las 22:00, hora de Bogotá (desde el 1-dic; antes, de 7:00 a 23:00) |
| Copias | Una instantánea del disco cada día a las 22:30, guardada 7 días |

**Costo estimado de staging:** ~US$18 al mes, con la máquina encendida 264 horas. Mientras conviven la máquina de compose y la nueva, unos US$10 más.

## Aplicar staging, paso a paso

**Antes:** el PR de la fase 4 integrado en `develop`, porque el primer arranque clona esa rama.

1. **DuckDNS:** en duckdns.org, crea el subdominio `inventaio-origen-stg`. Por ahora con cualquier IP; su IP real se pone en el paso 6.
2. **CloudShell** (us-east-2): clona la rama `develop` del repositorio, o actualízala si ya está. `main` solo cambia con cada release y todavía no trae `infra/`:
   ```bash
   git clone --branch develop https://github.com/ddelgadillod/InventaIO.git && cd InventaIO      # o: cd InventaIO && git switch develop && git pull
   ```
3. **Variables privadas:** crea `infra/staging/privado.auto.tfvars`. Git lo ignora y no sale de CloudShell. El bucket es el del traslado (guía de staging, §0); `aws s3 ls | grep inventaio` lo muestra:
   ```bash
   read -r -p "Correo para los avisos: " c
   read -r -p "Nombre del bucket del traslado: " b
   printf 'correo_avisos   = "%s"\nbucket_volcados = "%s"\n' "$c" "$b" > infra/staging/privado.auto.tfvars
   ```
4. **Plan:** `bash despliegue/aws/tofu.sh staging plan`.
   - La primera vez instala OpenTofu y crea el bucket del estado.
   - Revisa que diga **4 to import** (el rol, su perfil, su política y Session Manager) y **0 to destroy**.
   - Pégame solo la línea que empieza con `Plan:`. El resto trae ARN con el número de la cuenta.
   - Los proveedores quedan en `/tmp/inventaio-tofu/`, porque el directorio personal de CloudShell tiene 1 GB. Se borran al cerrar la sesión y `tofu.sh` los vuelve a bajar.
5. **Aplicar:** `bash despliegue/aws/tofu.sh staging apply` y escribe `yes`. Tarda unos 5 minutos; CloudFront es lo más lento.
6. **Salidas y DuckDNS:** `bash despliegue/aws/tofu.sh staging output`.
   - En DuckDNS, pon `ip_elastica` como IP de `inventaio-origen-stg`.
   - `url_publica` es la dirección del staging nuevo.
7. **Correo:** acepta la suscripción que llega de AWS Notifications. Sin eso no llegan los avisos.
8. **Primer arranque:** EC2 → `inventaio-staging-k3s` → Conectar → Session Manager:
   ```bash
   sudo tail -n 8 /var/log/inventaio-preparar.log
   ```
   Debe terminar en «listo», con el nodo `Ready` y la memoria disponible.
9. **Cuenta de humo**, en CloudShell: el correo y la clave que hoy están en `/opt/inventaio/estado/humo.env` de la máquina de compose. Se guardan cifrados, sin pasar por el chat ni por el repositorio:
   ```bash
   read -r -p "Correo de la cuenta de humo: " e; read -r -s -p "Clave: " c; echo
   aws ssm put-parameter --name /inventaio/staging/humo-email --type SecureString --value "$e" --overwrite >/dev/null
   aws ssm put-parameter --name /inventaio/staging/humo-clave --type SecureString --value "$c" --overwrite >/dev/null
   unset e c
   ```

## Segunda parte: la base, el primer despliegue y la web

**Antes:**
- la infraestructura aplicada, con los pasos 1 a 9;
- el PR de la segunda parte integrado y desplegado: ese despliegue publica también la web en S3 (paso «Web en S3 y CloudFront» del workflow «Desplegar»);
- `plan` y `apply` otra vez, porque la segunda parte agrega tres parámetros. El plan debe decir «3 to add».

En lo que sigue, `<tag>` es `sha-` más los 7 primeros caracteres del último commit de develop. Es el que muestra `/api/health` del staging de compose.

1. **Configuración**, en la máquina de compose (Session Manager): pégame lo que imprime esta línea. Son valores de configuración, sin secretos:
   ```bash
   sudo grep -E '^(LLM_|PROMPT_|PERFIL_|MEJORAS|FIDELIDAD|BEDROCK_|LOGIN_|FECHA_)' /opt/inventaio/estado/.env.prod
   ```
2. **Volcado**, en la misma máquina, como `ec2-user`:
   ```bash
   sudo -iu ec2-user bash /opt/inventaio/repo/scripts/bd/trasladar_staging.sh
   ```
   Lleva `dw` y `app` (los usuarios con sus claves) al bucket y termina con el nombre de la carpeta (`traslado-…`).
3. **La máquina nueva al día**, en `inventaio-staging-k3s` (Session Manager). Si se aplicó la infraestructura antes de integrar la segunda parte, el primer arranque clonó un develop anterior:
   ```bash
   sudo -u ec2-user git -C /opt/inventaio/repo pull --ff-only
   sudo AMBIENTE=staging bash /opt/inventaio/repo/despliegue/preparar_k3s.sh     # instala el servicio inventaio-al-dia
   ```
4. **Primer despliegue, la base y el despliegue con humo**, como `ec2-user` (`sudo -iu ec2-user`):
   ```bash
   bash /opt/inventaio/repo/scripts/desplegar.sh <tag> --primera-vez
   bash /opt/inventaio/repo/scripts/bd/restaurar_staging.sh traslado-…        # la carpeta del paso 2
   bash /opt/inventaio/repo/scripts/desplegar.sh <tag>
   ```
   - **El primer despliegue** baja las imágenes y crea los secretos en Parameter Store. Caddy saca su certificado: si `inventaio-origen-stg` todavía no apunta a la IP elástica, ese certificado no sale.
   - **La restauración** debe terminar con «PASÓ: … comprobaciones iguales al origen».
   - **El despliegue con humo** debe terminar con «Humo: 9 de 9», más `origen` e `ip_real` en ok.
5. **Revisiones de salida de la fase**, que hacemos juntos:
   - la memoria con `kubectl top pods -n inventaio` y `free -m`, para decidir entre t3.medium y t3.large;
   - que el agente llegue a Bedrock y la API no llegue a los metadatos de la máquina;
   - las alarmas en «OK» (CloudWatch → Alarmas);
   - el apagado de las 22:00 y el encendido de las 14:00, con `journalctl -u inventaio-al-dia` después de encender;
   - la primera instantánea del disco, que se toma a las 22:30.

## Reconstruir o cambiar

- **Cambiar algo:** se edita, pasa por un PR, y luego `plan` y `apply` desde CloudShell con `git pull`.
- **Reconstruir la máquina:** `bash despliegue/aws/tofu.sh staging apply -replace=module.ambiente.aws_instance.maquina`. El primer arranque deja k3s listo, y después se despliega el tag guardado en `/inventaio/staging/tag-actual`.
- **Una AMI nueva** no reemplaza la máquina por sí sola: `ami` y `user_data` están en `ignore_changes`.

## Corte (fase 5)

Mueve los despliegues automáticos a la máquina nueva. La de compose queda congelada con la versión entregada y con `inventaio-staging.duckdns.org` (P21). Antes, el PR del corte tiene que estar integrado y desplegado. En CloudShell, desde `InventaIO` en `develop` (`git pull`):

1. **El documento y la máquina de compose:**
   ```bash
   bash despliegue/aws/fase5_corte.sh
   ```
   Al final lista las máquinas: `inventaio-staging` debe aparecer con `Ambiente=staging-entregado`.
2. **La máquina nueva:**
   ```bash
   bash despliegue/aws/tofu.sh staging plan
   bash despliegue/aws/tofu.sh staging apply
   ```
   El plan debe decir `1 to add, 1 to change, 1 to destroy`:
   - el cambio es la etiqueta de la máquina, a `Ambiente=staging`;
   - lo que se agrega y lo que se destruye es la alarma de créditos, que se reemplaza por la de créditos cobrados.
3. **GitHub:** Settings → Environments → staging → Environment variables → `URL_PUBLICA`. Va la salida de `bash despliegue/aws/tofu.sh staging output -raw url_publica`.
4. **Comprobación:** desde ahí, cada merge a develop despliega en la máquina nueva. La verificación pública del workflow muestra la URL de CloudFront con el commit.

**Vuelta atrás:**
1. `bash despliegue/aws/tofu.sh staging apply -var etiqueta_ambiente=staging-k3s`;
2. `bash despliegue/aws/fase5_corte.sh --revertir`;
3. `URL_PUBLICA` de vuelta a `https://inventaio-staging.duckdns.org`.

## Producción (INV-69), paso a paso

Es el mismo módulo de staging, protegido contra el borrado y con horario: se enciende de lunes a sábado a las 13:00 y se apaga todos los días a las 21:00, hora de Bogotá (decisión del usuario del 11-dic). Mientras está apagada, la alarma de salud queda en silencio. Le suma:
- **La bodega en RDS** (`bd.tf`): PostgreSQL 16 en db.t4g.micro, cifrado, sin acceso público y solo desde la máquina. Tiene copias de 7 días con restauración a un punto en el tiempo, protección contra el borrado y tres alarmas: espacio, CPU y memoria. La clave del usuario va a Parameter Store, donde la lee el despliegue.
- **El chequeo de salud** (`salud.tf`): la propia máquina pide `/api/health` por CloudFront cada minuto (`scripts/salud_publica.sh`) y publica el resultado en CloudWatch, en Ohio. Si falla durante 3 minutos, o si deja de reportar porque la máquina se cayó, llega un correo al mismo tema de los avisos. El primer diseño usaba Route 53, pero sus métricas solo existen en N. Virginia y la política de la organización de la cuenta no deja crear recursos allí.
- **La máquina de tareas** (`tareas.tf`), la parte de MLOps: una t3.medium que EventBridge enciende los lunes. Valida el ETL, reentrena con MLflow y mide la deriva, y se apaga sola. Va sin NAT: subred pública sin puertos de entrada y S3 por el punto de acceso gratuito de la VPC. Su bucket es `inventaio-produccion-tareas-…`. La operación está en `docs/INV-69-guia-produccion.md`, sección 6.
- **El validador de la entrada** (`validador.tf`): una Lambda fuera de la VPC que revisa los cuatro archivos de `entrada/` el día que llegan y avisa por correo. Su zip lo arma OpenTofu en el plan, desde `scripts/tareas/validar_entrada.py`; por eso `infra/produccion` usa también el proveedor `hashicorp/archive`.

**Costo estimado de producción:** ~US$36 a 38 al mes. La máquina cuesta ~9 con el horario (unas 208 horas), la RDS ~14, la máquina de tareas ~2, el chequeo de salud menos de 1, y el resto, la IP, el disco y las alarmas.

**Antes:** el PR de producción integrado en `develop`.

1. **El rol de GitHub de producción**, en CloudShell, desde `despliegue/aws` del clon actualizado:
   ```bash
   ENTORNO=produccion bash fase1_despliegue_automatico.sh
   ```
   Crea `inventaio-gha-produccion`, que solo puede desplegar en máquinas con `Ambiente=produccion`. El presupuesto, el proveedor OIDC y el documento de despliegue ya existen: quedan como están. Al final muestra el ARN del rol, que va en el paso 7. No lo pegues en el chat.
2. **DuckDNS:** crea el subdominio `inventaio-origen-prod`. Por ahora, con cualquier IP; la real va en el paso 5.
3. **Variables privadas:** crea `infra/produccion/privado.auto.tfvars`, con el mismo correo y el mismo bucket del traslado que staging:
   ```bash
   read -r -p "Correo para los avisos: " c
   read -r -p "Nombre del bucket del traslado: " b
   printf 'correo_avisos   = "%s"\nbucket_volcados = "%s"\n' "$c" "$b" > infra/produccion/privado.auto.tfvars
   ```
4. **Plan y aplicación:**
   ```bash
   bash despliegue/aws/tofu.sh produccion plan
   bash despliegue/aws/tofu.sh produccion apply
   ```
   - El plan debe decir `0 to change, 0 to destroy`: todo es nuevo. Pégame solo la línea que empieza con `Plan:`.
   - La aplicación tarda unos 15 minutos, por la RDS y CloudFront.
5. **Salidas y DuckDNS:** `bash despliegue/aws/tofu.sh produccion output`. Pon `ip_elastica` como IP de `inventaio-origen-prod` en DuckDNS. `url_publica` es la dirección de producción.
6. **Correo:** acepta la suscripción de AWS Notifications de los avisos. La alarma de salud avisa hasta el primer despliegue: es lo esperado, porque todavía no hay aplicación.
7. **GitHub:** Settings → Environments → New environment → `produccion`.
   - **Required reviewers:** tú.
   - **Deployment branches and tags:** «Selected branches and tags», con una regla de etiqueta `v*.*.*`.
   - **Environment secrets:** `AWS_ROL_DESPLIEGUE`, con el ARN del paso 1.
   - **Environment variables:** `URL_PUBLICA`, con la salida `url_publica`.
8. **Primer arranque:** EC2 → `inventaio-produccion-k3s` → Conectar → Session Manager. Este comando debe terminar en «listo», con el nodo `Ready`:
   ```bash
   sudo tail -n 8 /var/log/inventaio-preparar.log
   ```

El primer despliegue, la bodega y los usuarios siguen en `docs/INV-69-guia-produccion.md`.
