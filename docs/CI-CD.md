# CI/CD de InventAI/o

Qué corre en GitHub Actions, cómo correr lo mismo en local y qué queda fuera
del CI. Requerimientos y decisiones (D1 a D20) en `docs/INV-24-requerimientos.md`.

## Workflows

| Workflow | Cuándo corre | Qué hace |
| --- | --- | --- |
| `ci.yml` (CI) | PR y push a `develop` y `main` | Calidad del código sin datos reales |
| `images.yml` (Imágenes) | PR y push a `develop` y `main`, etiquetas `vX.Y.Z`, lunes a las 6:00 (Bogotá) y a demanda | Imágenes de producción: build, Trivy, verificación, publicación en GHCR |
| `desplegar.yml` (Desplegar) | Lo llama «Imágenes» después de publicar en `develop`; a mano con un tag cuando llegue a `main` | Despliegue en staging por Session Manager, con humo y vuelta al tag anterior (sección «Despliegue automático») |
| Dependabot (`.github/dependabot.yml`) | Lunes a las 6:00 (Bogotá) | PR agrupados hacia `develop` con las actualizaciones de acciones, pip, npm y Docker |

**Jobs de calidad (`ci.yml`)**

| Check | Pasos |
| --- | --- |
| Core API (ruff + pytest) | ruff; pytest sin la marca `integracion`, con cobertura mínima de 70 %; pip-audit; OpenAPI sin diferencias |
| ML Service (ruff + pytest) | ruff; pytest (las de la marca `bodega` se saltan), con cobertura mínima de 90 %; pip-audit; SHA-256 de los modelos |
| ETL (ruff + pytest) | ruff; pytest, con cobertura mínima de 40 %; pip-audit |
| Base de datos (migración y validación) | `scripts/bd/probar.sh` contra un Postgres 16 efímero: `init.sql` dos veces sin cambios de esquema, datos sintéticos, volcar, restaurar, validar y detectar una fila alterada (INV-34) |
| Build frontend (Vite) | ESLint; Vitest con cobertura mínima de 80 %; `npm audit` de producción; build |
| Infraestructura (OpenTofu) | `tofu fmt -check` y `tofu validate` de `infra/staging`, con los proveedores del archivo de bloqueo y sin credenciales. El plan y la aplicación se corren en CloudShell (`infra/README.md`) |

**ESLint.** `npm run lint` da 0 errores y 3 avisos conocidos, los tres de `src/hooks/useConsulta.js` (`react-hooks/refs`, `react-hooks/set-state-in-effect` y `react-hooks/exhaustive-deps`). Es el hook de todas las consultas y lo cubren pruebas de tiempos y cancelación, así que su refactor queda pendiente. El CI falla con los errores y reporta los avisos.

**Jobs de imágenes (`images.yml`)**

| Check | Qué hace | Cuándo |
| --- | --- | --- |
| Imagen api, Imagen ml-service, Imagen nlp-agent e Imagen web | Build; Trivy falla con CRITICAL que tengan corrección y deja los HIGH en el resumen | PR y push |
| Imágenes sanas (docker-compose.verify.yml) | Las cuatro arrancan sanas, sin root, y Nginx pasa `/api` al Core API | PR y push |
| Kubernetes (k3d) | kubeconform sobre las variantes de `k8s/`, y `k8s/probar_k3d.sh` con las cuatro imágenes en un clúster k3s: Pod Security, reglas de red, la cabecera secreta de Caddy, la IP del visitante, la migración, Redis con AOF y el humo sin cuenta. No detiene la publicación hasta el corte de staging a k3s (fase 5 del plan) | PR y push |
| Publicar … | GHCR con los tags de abajo; es el único job con `packages: write` | Push a `develop` o `main` y etiquetas |
| Escaneo semanal … | Trivy sobre las imágenes publicadas en `develop` | Lunes y a demanda |
| Desplegar staging | Llama a `desplegar.yml` con el commit publicado | Push a `develop`, después de publicar |

Las cuatro imágenes se publican como `ghcr.io/ddelgadillod/inventaio-{api,ml-service,nlp-agent,web}`, con estos tags:
- `sha-<7 caracteres>` siempre;
- `develop` o `main`, según la rama;
- `vX.Y.Z` y `latest` en las etiquetas de versión.

El compose de producción usa `sha-…` o `vX.Y.Z`, nunca `latest`.

Los umbrales de cobertura viven en el `.coveragerc` de cada servicio y en `frontend/vite.config.js`. Así, la corrida local aplica la misma regla que el CI.

## Correr lo mismo en local

Desde la raíz del repositorio, con el entorno conda de `docs/AMBIENTE-DESARROLLO.md`. Ese entorno trae las herramientas de `requirements-dev.txt`.

```bash
# Ruff, con la versión fijada en requirements-dev.txt
~/venvs/inventaio/bin/ruff check api ml_service etl_real nlp_agent

# Pruebas sin Postgres, como en el CI
docker run --rm --network none -v "$PWD/api:/app:ro" -e COVERAGE_FILE=/tmp/.coverage -w /app \
  inventaio-api python -m pytest -p no:cacheprovider -m "not integracion" --cov=.
(cd ml_service && POSTGRES_PORT=1 ~/venvs/inventaio/bin/python -m pytest --cov=.)   # puerto cerrado: sin bodega
(cd etl_real && ~/venvs/inventaio/bin/python -m pytest tests --cov=.)
(cd nlp_agent && OLLAMA_BASE_URL=http://127.0.0.1:1 ~/venvs/inventaio/bin/python -m pytest -m "not llm" --cov=.)   # sin modelo

# Auditoría de dependencias, con las excepciones aceptadas
for s in api ml_service nlp_agent; do
  PATH=~/venvs/inventaio/bin:$PATH python .github/scripts/pip_audit.py -r $s/requirements.txt --no-deps --disable-pip
done
PATH=~/venvs/inventaio/bin:$PATH python .github/scripts/pip_audit.py -r etl_real/requirements.txt

# OpenAPI versionado y hashes de los modelos
docker compose exec api python -m tests.postman.exportar_openapi
git diff --exit-code api/tests/postman/inventaio-core-api.openapi.yml
(cd models && sha256sum -c SHA256SUMS)

# Frontend (Node 22)
cd frontend && npm run lint && npm run test:cov && npm run build && npm audit --omit=dev --audit-level=high; cd ..

# Imágenes de producción: sanas, sin root, y el proxy de Nginx
docker compose -f docker-compose.verify.yml up -d --build --wait --wait-timeout 240
curl -s localhost:18088/api/health
docker compose -f docker-compose.verify.yml down
```

Trivy, con la misma imagen y el mismo digest de `images.yml`:

```bash
TRIVY=aquasec/trivy:0.75.0@sha256:af6acf9a6b85dfe389a1941505c0ce9efef52a4719635e1a962f022a3d855daa
mkdir -p /tmp/trivy && docker save inventaio-web:verify -o /tmp/trivy/imagen.tar
docker run --rm -v /tmp/trivy:/scan -v "$PWD/.trivyignore:/trivyignore:ro" "$TRIVY" \
  image --input /scan/imagen.tar --cache-dir /scan/cache --quiet --scanners vuln \
  --ignorefile /trivyignore --severity CRITICAL,HIGH --ignore-unfixed
```

## Pruebas solo locales

La bodega real sale de exportes de Siigo del negocio y no está en GitHub. Por
eso el CI no corre 73 pruebas: 56 de `api` (marca `integracion`) y 17 de
`ml_service` (marca `bodega`). Son las que llevan la cobertura de la API por
encima del 80 %. Se corren en local antes de cada merge a `develop`; la
plantilla de PR tiene la casilla.

**Contra qué foto.** Estas pruebas esperan la foto de la configuración por defecto del ETL: ventas 2022-2025 e
inventario al 31-dic-2025, con la venta sin IVA desde INV-82. La base local de operación tiene otra foto, así que se
corren contra la pila de pruebas, con su propia base (`inventaio_dic2025`), su API en el puerto 8012 y su ML Service
en el 8013:

```bash
bash scripts/bd/pila_pruebas.sh construir     # una vez: el ETL por defecto en una carpeta aparte y su carga
bash scripts/bd/pila_pruebas.sh levantar      # los dos contenedores, con los usuarios de prueba
```

**Montos privados.** Los montos en pesos de la bodega no van al repositorio, que es público. Las pruebas los comparan
entre rutas (por ejemplo, el total del administrador de bodega con las ventas del mes del gerente) y, si
`INVENTAIO_ESPERAS` apunta al archivo privado (en local, `evidencias/esperas/montos_foto_2025-12-31.json`), también
contra sus valores. Sin él, esas verificaciones se saltan. El archivo es un JSON plano: `valorizado_principal`,
`ventas_mes_red`, `ventas_mes_principal` y `ventas_mes_licores`, más la foto y la fecha en que se obtuvo.

```bash
M=evidencias/esperas/montos_foto_2025-12-31.json
docker cp $M inventaio-api-dic2025:/tmp/esperas.json
docker exec -e INVENTAIO_ESPERAS=/tmp/esperas.json inventaio-api-dic2025 python -m pytest
(cd ml_service && POSTGRES_HOST=localhost POSTGRES_DB=inventaio_dic2025 ~/venvs/inventaio/bin/python -m pytest)
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps({'values': [{'key': k, 'value': str(v)} \
  for k, v in d.items() if isinstance(v, (int, float))]}))" $M > /tmp/montos.postman_environment.json
npx newman run api/tests/postman/INV-25.postman_collection.json --env-var baseUrl=http://127.0.0.1:8012 \
  -e /tmp/montos.postman_environment.json --timeout-request 120000
npx newman run api/tests/postman/INV-26-fix.postman_collection.json --env-var baseUrl=http://127.0.0.1:8012 \
  -e /tmp/montos.postman_environment.json
for t in consulta inventario alertas reportes recomendaciones; do bash api/tests/test_$t.sh; done
```

Lo mismo, registrado en MLflow: `INVENTAIO_ESPERAS=… python -m evaluacion.pruebas_mlflow` (ver docs/NLP-AGENT.md),
que va por defecto contra la pila de pruebas.

Los scripts `api/tests/test_*.sh` van por defecto contra la pila de pruebas; `BASE` cambia la dirección de la API y
`ML`, en test_recomendaciones.sh, la del ML Service.
`api/tests/test_auth.sh` cambia contraseñas: no correrlo sobre una base compartida.

## Dependencias

**Dónde se fijan.**
- Producción: el `requirements.txt` de cada servicio. Los de `api`, `ml_service` y `nlp_agent` fijan todas las versiones, transitivas incluidas (pip freeze en un `python:3.11-slim` limpio).
- Desarrollo y CI: `requirements-dev.txt` en la raíz (ruff, pytest, pip-audit). Es el único lugar donde se fija ruff. Subirlo es un cambio deliberado: la 0.16 activa reglas nuevas por defecto, entre ellas B008, que choca con los `Depends()` de FastAPI.

**Actualizar una dependencia de producción**
1. Cambiar su versión en el `requirements.txt` del servicio.
2. Volver a congelar en limpio y reemplazar las líneas fijadas, dejando el encabezado:
   ```bash
   docker run --rm -v "$PWD/api:/x:ro" python:3.11-slim \
     sh -c 'pip install -q -r /x/requirements.txt && pip check && pip freeze --exclude pip'
   ```
3. Correr pip-audit.
4. Reconstruir los contenedores: `docker compose up -d --build --no-deps ml-service api`.
5. Actualizar el entorno conda:
   ```bash
   ~/venvs/inventaio/bin/pip install -r ml_service/requirements.txt -r requirements-dev.txt
   ```
6. Correr las pruebas solo locales.

Los PR de Dependabot se aceptan igual.

**Excepciones.** Una vulnerabilidad conocida que no tiene corrección, o que no
aplica, se acepta por escrito y con fecha de vencimiento. Al vencer, el CI
vuelve a fallar hasta que alguien la revise.
- pip-audit: `.github/pip-audit-excepciones.txt`, una línea por excepción (ID, vencimiento, paquete y motivo). Hoy tiene una: LightGBM (CVE-2026-92786), sin versión corregida, que vence el 31 de enero de 2027. Las de ecdsa y python-jose, que vencían el 2 de noviembre de 2026, se quitaron el 28 de octubre al cambiar python-jose por PyJWT.
- Trivy: `.trivyignore`, con el motivo en un comentario y `exp:AAAA-MM-DD`. Hoy no tiene ninguna.

## Imágenes

| Imagen | Base | Usuario | Puerto | Notas |
| --- | --- | --- | --- | --- |
| `api` | `python:3.11-slim` | 10001 | 8000 | El target `prod` es el de por defecto. El `dev`, que usa el compose de desarrollo, agrega `requirements-dev.txt` |
| `ml-service` | `python:3.11-slim` | 10001 | 8001 | Los modelos van dentro. Llegan por el contexto adicional `models`, y el build falla si no coinciden con `models/SHA256SUMS` |
| `nlp-agent` | `python:3.11-slim` | 10001 | 8002 | Interno: no publica puerto. Su `HEALTHCHECK` es `/health`, que no consulta Ollama; `/ready` sí (INV-30) |
| `web` | `nginxinc/nginx-unprivileged:1.31-alpine` (mainline, temporal) | 101 | 8080 | Sin root no se puede abrir el 80. En el compose de producción no publica puertos: le llega Caddy, que pone el TLS (INV-34) |

Las de producción:
- no llevan pruebas, pip, setuptools ni wheel;
- aplican los parches de Debian al construir;
- tienen `HEALTHCHECK`.

La raíz del repositorio nunca es contexto de build: en el disco de desarrollo tiene `data/` (exportes del negocio) y `.env`.

**Modelos.** `notebooks/exportar_parametros_features.py` regenera `models/SHA256SUMS` al final de cada exportación. La exportación de los modelos (`exportar_modelos_nivel1_v2.py`) llama a ese script. El CI falla si:
- un archivo de `models/` cambia sin volver a exportar;
- hay un archivo de `models/` que no está en `SHA256SUMS`.

**OpenAPI.** Si cambia la API, se regenera con `docker compose exec api python -m tests.postman.exportar_openapi` y el YAML va en el mismo commit.

## Cadena de suministro

- **Acciones:** van fijadas por SHA completo, con la versión en un comentario; Dependabot las actualiza.
- **Permisos:** `contents: read` en todo el workflow; `packages: write` solo en el job que publica. `actions/checkout` no deja las credenciales en el disco.
- **Trivy:**
  - corre por su imagen oficial fijada por digest, no por `trivy-action`, cuyas etiquetas se reescribieron en marzo de 2026 con código que robaba secretos (CVE-2026-33634);
  - escanea la imagen exportada a un tar, sin el socket de Docker y sin secretos.

## Configuración del repositorio (persona propietaria)

Esto no vive en el código: se hace una vez en GitHub, al integrar INV-24. **Hecho el 8 de octubre de 2026**; el estado de cada paso está abajo.

1. **Ruleset de `main` (D17).** En Settings → Rules → Rulesets → New branch ruleset:
   - Nombre `main`, en estado Active, con destino la rama por defecto: *Target branches → Add target → Include default branch*. Sin ese paso el ruleset queda activo pero sin rama objetivo y no protege nada.
   - Activar Restrict deletions, Block force pushes y Require a pull request before merging (0 aprobaciones: hay una sola persona).
   - Activar Require status checks to pass, con estos checks:
     - Core API (ruff + pytest)
     - ML Service (ruff + pytest)
     - ETL (ruff + pytest)
     - Build frontend (Vite)
     - Imagen api
     - Imagen ml-service
     - Imagen web
     - Imágenes sanas (docker-compose.verify.yml)
     - NLP Agent (ruff + pytest)
     - Imagen nlp-agent

     Los dos del agente (INV-30) se sumaron el 24 de noviembre de 2026, después de v3.0.0: desde entonces son 10 checks.
   - Sin lista de bypass.
   - El buscador de checks solo muestra los que corrieron en el repositorio en la última semana.

   Estado: activo (id 24739330). Se verifica con `curl https://api.github.com/repos/ddelgadillod/InventaIO/rules/branches/main`, que debe listar `deletion`, `non_fast_forward`, `pull_request` y `required_status_checks`; un `[]` significa que no se aplica a `main`. Desde entonces un release es una PR de `develop` a `main` en GitHub: el ruleset no deja empujar a `main`, tampoco a la persona propietaria.

   `develop` queda sin ruleset: se sigue integrando con merge local y push, y el CI avisa después del push.
2. **Escaneo de secretos.** En Settings → Advanced Security (antes, "Code security"), activar Secret scanning y Push protection. Son gratis en repositorios públicos. Estado: ya estaban activos (`security_and_analysis` en la API del repositorio).
3. **Paquetes.** Después de la primera publicación, en cada paquete de GHCR (perfil → Packages):
   - confirmar que esté conectado al repositorio;
   - fijar su visibilidad. Pública, como el repositorio, deja que la instancia de INV-34 los descargue sin credenciales; las imágenes no traen datos del negocio. Estado: tras la primera publicación (8 de octubre de 2026), `inventaio-api`, `inventaio-ml-service` e `inventaio-web` quedaron conectados al repositorio y públicos, porque heredan su visibilidad; la descarga anónima funciona.

## Agregar un servicio

Así se agregó el agente de PLN (`nlp-agent`, INV-30):

1. **Dockerfile:** sin root, con `HEALTHCHECK` y sin herramientas de prueba en la imagen final.
2. **`images.yml`:** una fila en la lista `servicios`.
3. **`docker-compose.verify.yml`:** el servicio, y su comprobación en el job `verificar`. Si el servicio valida secretos al arrancar, como el Core API y el ML Service (INV-66), corre allí con `ENTORNO: staging` y secretos de mentira.
4. **Kubernetes:** su Deployment y su Service en `k8s/base`, sus reglas de red en `k8s/base/red.yaml`, la imagen en `images` de la base y de `k8s/overlays/ci`, su build en el job `kubernetes` de `images.yml` y su nombre en `SERVICIOS` de `scripts/desplegar.sh` y de `k8s/probar_k3d.sh`.
5. **Si es Python:**
   - un job en `ci.yml` como el de ML Service;
   - un `requirements.txt` congelado y un `.coveragerc` con su umbral;
   - su carpeta en `src` de `ruff.toml`;
   - en Dependabot, su carpeta en `pip` y `docker`.
6. **Ollama:** no se construye; se usa la imagen oficial con tag fijo.

## Despliegue a staging

Paso a paso en la consola y en la instancia: `docs/INV-34-guia-staging.md`. En la instancia, como `ec2-user`:

| Comando | Qué hace |
| --- | --- |
| `bash scripts/desplegar_staging.sh <tag>` | Saca los archivos del tag con `git archive`, baja las cuatro imágenes (si falta una, no toca lo que corre), aplica `migrar.sh`, levanta todo esperando a que quede sano y corre `scripts/humo_staging.py`. Si algo falla, vuelve solo al tag anterior y sale con 1 |
| `bash scripts/desplegar_staging.sh --reversa` | Vuelve al tag anterior y corre el humo |
| `bash scripts/bd/restaurar_staging.sh <carpeta>` | Baja un volcado del bucket con el rol de la instancia, lo restaura y lo valida contra su huella |

**Pruebas de humo:** HTTP redirige a HTTPS con un certificado válido; `/` trae HSTS y CSP; `/api/health`, la versión y el commit del tag; login de la cuenta de humo; sucursales; alertas con IA; una pregunta a Vera que termina en `done`; y un 404 del api. Solo imprimen nombres y resultados.

**Costo mensual** (us-east-2): encendida todo el mes, ~US$37 (t3.medium US$0,0416 por hora, disco de 30 GB US$2,40 e IP elástica US$3,65); apagada, ~US$6. Bedrock, ~US$0,0011 por pregunta. El dominio no se cobra en AWS.

## Despliegue automático (fase 1 de `docs/INFRA-k3s-serverless-requerimientos.md`)

Cada push a `develop` termina desplegado en staging, sin entrar a la instancia:

```
push a develop ─▶ Imágenes: build, Trivy, verificación, publicación de sha-xxxxxxx
                    └─▶ Desplegar staging (desplegar.yml, entorno «staging» de GitHub)
                          OIDC → rol inventaio-gha-staging → Session Manager: documento inventaio-desplegar
                          → en la instancia, como ec2-user: git pull y scripts/desplegar.sh sha-xxxxxxx en k3s
                            (desde el corte de la fase 5), o scripts/desplegar_staging.sh en compose
                          → humo; si falla, vuelve solo al tag anterior
                          → GitHub recibe solo el código de salida: 0 desplegado, 1 volvió al anterior, 2 no tocó nada
                    └─▶ Web en S3 y CloudFront (fase 4): la web de la imagen del tag, si el ambiente ya tiene infra/
                    └─▶ Verificación pública: /api/health responde con el commit del tag
```

- **Credenciales:** ninguna llave de AWS en GitHub. El entorno «staging» guarda en el secreto `AWS_ROL_DESPLIEGUE` el ARN del rol, que no es una llave pero lleva el número de la cuenta. El rol confía solo en `repo:ddelgadillod/InventaIO:environment:staging` y solo puede mandar el documento `inventaio-desplegar` a las máquinas con la etiqueta `Ambiente=staging`.
- **Lo que se publica:** el registro de Actions es público. Muestra el tag, el resultado y la duración, con el id de la máquina oculto. La salida del script, que nombra datos del negocio, queda en Session Manager → Run Command, con el comentario «GitHub Actions <id de la corrida>».
- **Máquina apagada:** el trabajo avisa y no falla, y la web se publica igual. En k3s, la máquina se pone al día con develop al encender (`scripts/al_dia.sh`). En compose, ese tag se despliega a mano o con el próximo push.
- **Web en S3 (fase 4):** se saca de la imagen `web` del tag y se sube al bucket del ambiente, que sale de Parameter Store (`bucket-web` y `distribucion-web`), igual que la distribución que se invalida.
  - Lo de `assets/` se guarda un año; el resto se revisa en cada visita.
  - Al final comprueba que CloudFront sirva el `index.html` recién subido.
  - Si el despliegue en la máquina falló, la web no cambia.
  - Mientras el ambiente no tenga `infra/` aplicado, el paso no hace nada.
- **Uno a la vez:** un despliegue por ambiente. Si llegan varios mientras corre uno, solo queda el último.
- **Una máquina por ambiente:** si dos llevan la misma etiqueta `Ambiente`, por ejemplo a mitad del corte, el trabajo se detiene sin desplegar en ninguna.
- **Pausar los despliegues,** por ejemplo durante una prueba de carga: en el entorno «staging» de GitHub, activar «Required reviewers». Cada despliegue queda esperando una aprobación.
- **Lo crea en AWS** `despliegue/aws/fase1_despliegue_automatico.sh`, en CloudShell: el presupuesto mensual, el proveedor OIDC, el rol, el documento y las etiquetas de la instancia. Es idempotente.
- **Por qué no es un workflow aparte con `workflow_run`:** ese evento solo corre el archivo que está en `main`, y `main` cambia solo con cada release.
- **`secrets: inherit`:** el trabajo `desplegar-staging` se lo pasa a `desplegar.yml`. Un workflow reutilizable no recibe secretos si no se le pasan, ni siquiera los del entorno que declara su propio trabajo. La primera corrida, el 25-nov, falló por eso: la acción de AWS no tenía rol que asumir. Si el secreto falta, ahora el paso «Rol del entorno» lo dice con claridad.

## Contrato con INV-34

| Elemento | Definición |
| --- | --- |
| Imágenes | Las de GHCR, con tag `sha-…` o `vX.Y.Z` |
| Salud | `GET /api/health` en `api` y `ml-service`, `GET /health` en `nlp-agent` y `GET /` en `web`; las cuatro con `HEALTHCHECK` |
| Usuario y puertos | Ninguna corre como root, tampoco Caddy (uid 10003, sin capacidades). `web` escucha en 8080 por HTTP; el TLS lo pone Caddy (INV-34, B14) |
| Compose | `docker-compose.prod.yml` (INV-66): imágenes por tag (`INVENTAIO_TAG`), sin `build` ni pgAdmin, con reinicio automático y logs con tope. Las variables van en `.env.prod`, que no se versiona; la plantilla es `.env.prod.example`. INV-34 le agregó Caddy con TLS, las variables de Bedrock y una red con subred fija |
| Red | Solo `caddy` publica puertos (80 y 443). `web`, `api`, `ml-service`, Redis, Ollama y el agente quedan en la red interna (`172.30.0.0/24`); Postgres es RDS en producción (INV-69) y un contenedor sin puertos publicados en staging |
| Modelos | Dentro de la imagen de `ml-service`; S3 queda solo para las copias de seguridad |
| Variables | `POSTGRES_*`, `REDIS_*`, `ML_SERVICE_URL`, `JWT_SECRET_KEY`, `MODELOS_DIR`. Sin `ENTORNO=desarrollo`, el Core API y el ML Service no arrancan con los valores del repositorio ni con una `JWT_SECRET_KEY` de menos de 32 bytes, y el error no muestra los valores (INV-66, H1 y H7). `ENTORNO` admite `desarrollo`, `staging` y `produccion`; si falta, se asume producción |
| CORS | `CORS_ORIGENES` vacía: Nginx sirve la aplicación y `/api` desde el mismo origen. El ML Service no tiene CORS |
| IP del cliente | Nginx sobrescribe `X-Forwarded-For` con `$remote_addr` y el Core API confía en él (`FORWARDED_ALLOW_IPS=*`, solo en el compose de producción). Detrás de Caddy, `despliegue/nginx-ip-real.conf` toma la IP y el esquema del cliente de `X-Forwarded-For` y `X-Forwarded-Proto`, solo desde la subred del compose; sin eso, el límite de login por IP quedaría en uno para todos (INV-34, B15) |
| Usuarios | `python -m scripts.seed_usuarios --nube` en el contenedor `api`: una clave aleatoria por usuario, mostrada una sola vez. Sin `--nube`, el seed de `admin123` se niega a correr fuera de desarrollo |
| Cabeceras | `frontend/nginx/cabeceras-seguridad.conf`, que Nginx pone también detrás de Caddy: CSP completa con `'self'` (INV-68), nosniff, sin iframes y HSTS, que rige desde que haya TLS |
| Versión en la interfaz | La imagen web recibe `ARG VITE_COMMIT` (INV-68): la barra superior y el login muestran `v<package.json> · <commit>`. `images.yml` le pasa el commit, y también al api, que lo devuelve en `commit` de `/api/health` (INV-34, B17) |
| Despliegue | En staging, automático en cada push a `develop` (sección «Despliegue automático»), o a mano desde Session Manager con `scripts/desplegar_staging.sh`: por tag, con pruebas de humo y reversa (INV-34, C6). Producción, por tag `vX.Y.Z` y con aprobación manual, en la fase 6 del mismo plan |
| OIDC | El repositorio es anterior al 15 de julio de 2026 y conserva el claim `sub` clásico (`repo:ddelgadillod/InventaIO:…`), salvo que se active el formato nuevo o se renombre |
