#!/usr/bin/env bash
# InventAI/o — Corrida de la máquina de tareas (INV-69, tareas 10 a 14; MLOps de la Actividad 15 del Taller 3).
#
# La lanza el servicio inventaio-tareas en cada arranque (EventBridge enciende la máquina los lunes a las 6:00). A mano,
# por Session Manager, como ec2-user:
#   touch /opt/inventaio/tareas/no-apagar            # para que la máquina no se apague al terminar
#   bash /opt/inventaio/repo/scripts/tareas/corrida.sh [--simular-deriva 1.6] [--simular-descalibracion 3] [--sin-reentrenar]
#
# Pasos. Cada uno deja su estado en el resumen; si uno falla, siguen los que no dependen de él:
#   1. versión: el código del tag desplegado en producción (/inventaio/produccion/tag-actual), en un worktree aparte;
#   2. entrada: los insumos de s3://<bucket>/entrada/ (ventas.csv, sucursales.csv, inventario.xlsx y entrada.json);
#      sin ellos termina con «sin entrada»;
#   3. ETL: la cadena completa de etl_real con esos insumos, y las sumas de sus CSV contra la referencia versionada
#      (scripts/tareas/referencia/<referencia>.sha256);
#   4. bodega de prueba: un PostgreSQL temporal en esta máquina, con init.sql y cargar_postgres.py, y su huella contra la
#      de la bodega restaurada en producción. Nunca toca la RDS;
#   5. reentrenamiento: reentrenar_nivel1.py con la regla vigente, con MLflow local (registro en el disco, copiado a S3
#      después de cada corrida; artefactos en S3). Un candidato que pase la regla queda en candidatos/<fecha>/ con sus
#      huellas: una persona abre el PR;
#   5b. calibración (INV-73): una vez por mes de datos, la cobertura del pronóstico por rama y estrato con el comando del
#      servicio de pronóstico (código de producción) contra la bodega de prueba, comparando también los lotes que guarda
#      la máquina de producción cada lunes en predicciones/ del bucket de la bodega. MLflow como el reentrenamiento; los
#      grupos fuera de tolerancia van a CloudWatch (alarma en infra/produccion/tareas.tf);
#   6. deriva: scripts/tareas/deriva.py, publicada en CloudWatch (la alarma está en infra/produccion/tareas.tf);
#   7. resumen: resultados/<fecha>/ con resumen.json y el registro, y un aviso por SNS con los estados, sin cifras.
# El código del ETL, del modelo y de scripts/bd es el de producción; el de las tareas (este script, deriva.py, la
# referencia y las dependencias) es el de develop, que el servicio pone al día antes de cada corrida.
# Sale con 0 si ningún paso falló. Las variables TAREAS_* solo sirven para probarlo fuera de AWS.
set -uo pipefail

BASE=${INVENTAIO_BASE:-/opt/inventaio}
T=$BASE/tareas
REPO=${TAREAS_REPO:-$BASE/repo}
VERSION_DIR=$T/version
VENV=${TAREAS_VENV:-$T/venv}
REGION=us-east-2
PUERTO=${TAREAS_PUERTO_MLFLOW:-5000}
# shellcheck source=/dev/null
source "$T/config.env"          # TAREAS_BUCKET, TAREAS_BUCKET_BD y TAREAS_TEMA (los deja el primer arranque)
ARTEFACTOS=${TAREAS_ARTEFACTOS:-s3://$TAREAS_BUCKET/mlflow/artefactos}

SIMULAR=""
SIMULAR_CAL=""
REENTRENAR=1
while [[ $# -gt 0 ]]; do
    case $1 in
        --simular-deriva) SIMULAR=$2; shift 2 ;;
        --simular-descalibracion) SIMULAR_CAL=$2; shift 2 ;;
        --sin-reentrenar) REENTRENAR=0; shift ;;
        *) echo "uso: corrida.sh [--simular-deriva FACTOR] [--simular-descalibracion FACTOR] [--sin-reentrenar]" >&2
           exit 2 ;;
    esac
done

FECHA=$(date +%Y%m%d-%H%M)
DIR=$T/corridas/$FECHA
mkdir -p "$DIR"
exec > >(tee -a "$DIR/corrida.log") 2>&1
RESUMEN=$DIR/resumen.json
echo '{}' > "$RESUMEN"
FALLAS=0

paso() { echo; echo "== $(date +%H:%M:%S) $*"; }
# anotar <clave> <valor JSON>: guarda un dato en el resumen
anotar() { jq --argjson v "$2" ".$1 = \$v" "$RESUMEN" > "$RESUMEN.tmp" && mv "$RESUMEN.tmp" "$RESUMEN"; }
texto() { jq -Rn --arg t "$1" '$t'; }
fallo() { FALLAS=$((FALLAS + 1)); anotar "$1" "$(jq -n --arg e "$2" '{estado: "falla", error: $e}')"; echo "FALLA: $2"; }
s3() { aws s3 "$@" --region "$REGION" --only-show-errors; }

anotar fecha "$(texto "$FECHA")"
anotar simulada "$(jq -n --arg s "$SIMULAR" 'if $s == "" then null else ($s | tonumber) end')"
anotar calibracion_simulada "$(jq -n --arg s "$SIMULAR_CAL" 'if $s == "" then null else ($s | tonumber) end')"

# MLflow local, para el reentrenamiento y la calibración: el registro en el disco, copiado a S3 al detenerlo
REGISTRO=$T/mlflow/mlflow.db
MLFLOW_PID=""
mlflow_arrancar() {
    [[ -n $MLFLOW_PID ]] && return 0
    mkdir -p "$(dirname "$REGISTRO")"
    [[ -f $REGISTRO ]] || s3 cp "s3://$TAREAS_BUCKET/mlflow/registro/mlflow.db" "$REGISTRO" 2>/dev/null || true
    "$VENV/bin/mlflow" server --backend-store-uri "sqlite:///$REGISTRO" \
        --default-artifact-root "$ARTEFACTOS" --host 127.0.0.1 --port "$PUERTO" --workers 1 \
        >> "$DIR/mlflow.log" 2>&1 &
    MLFLOW_PID=$!
    for _ in $(seq 60); do curl -sf "http://127.0.0.1:$PUERTO/health" >/dev/null && break; sleep 2; done
}
mlflow_detener() {
    [[ -n $MLFLOW_PID ]] || return 0
    kill "$MLFLOW_PID" 2>/dev/null; wait "$MLFLOW_PID" 2>/dev/null
    MLFLOW_PID=""
    s3 cp "$REGISTRO" "s3://$TAREAS_BUCKET/mlflow/registro/mlflow.db"
}

# ── 1. Versión ──────────────────────────────────────
paso "1. Versión de producción"
tag=$(aws ssm get-parameter --region "$REGION" --name /inventaio/produccion/tag-actual --query Parameter.Value \
    --output text 2>/dev/null) || tag=""
[[ -n $tag && $tag != None ]] || tag=develop
case $tag in
    sha-*) ref=${tag#sha-} ;;
    develop) ref=origin/develop ;;
    *) ref=$tag ;;
esac
git -C "$REPO" fetch --quiet --tags origin
git -C "$REPO" worktree remove --force "$VERSION_DIR" 2>/dev/null || rm -rf "$VERSION_DIR"
git -C "$REPO" worktree prune
if git -C "$REPO" worktree add --quiet --detach "$VERSION_DIR" "$ref"; then
    commit=$(git -C "$VERSION_DIR" rev-parse --short HEAD)
    echo "Tag $tag ($commit)"
    anotar version "$(jq -n --arg t "$tag" --arg c "$commit" '{tag: $t, commit: $c}')"
else
    fallo version "no se pudo sacar $ref"
    VERSION_DIR=$REPO
fi

# El entorno de Python al día con las dependencias de las tareas
req=$REPO/scripts/tareas/requirements.txt
if [[ $(sha256sum < "$req" | cut -d' ' -f1) != $(cat "$VENV/.requisitos" 2>/dev/null) ]]; then
    echo "Dependencias nuevas: se instalan"
    "$VENV/bin/pip" install -q -r "$req" && sha256sum < "$req" | cut -d' ' -f1 > "$VENV/.requisitos"
fi
PY=$VENV/bin/python

# ── 2. Entrada ──────────────────────────────────────
paso "2. Entrada"
ENTRADA=$T/entrada
mkdir -p "$ENTRADA"
s3 sync "s3://$TAREAS_BUCKET/entrada/" "$ENTRADA/" --delete
if [[ ! -f $ENTRADA/entrada.json ]]; then
    echo "Sin entrada: no hay s3://…/entrada/entrada.json"
    anotar entrada '{"estado": "sin entrada"}'
    HAY_ENTRADA=0
else
    HAY_ENTRADA=1
    faltan=$(for f in ventas.csv sucursales.csv inventario.xlsx; do [[ -s $ENTRADA/$f ]] || printf '%s ' "$f"; done)
    if [[ -n $faltan ]]; then
        fallo entrada "faltan en la entrada: $faltan"
        HAY_ENTRADA=0
    else
        INV_FECHA=$(jq -r .inventario_fecha "$ENTRADA/entrada.json")
        REFERENCIA=$(jq -r '.referencia // empty' "$ENTRADA/entrada.json")
        huella_entrada=$(cd "$ENTRADA" && sha256sum ventas.csv sucursales.csv inventario.xlsx | sha256sum | cut -c1-12)
        echo "Inventario al $INV_FECHA; referencia ${REFERENCIA:-ninguna}; huella de la entrada $huella_entrada"
        anotar entrada "$(jq -n --arg f "$INV_FECHA" --arg r "$REFERENCIA" --arg h "$huella_entrada" \
            '{estado: "ok", inventario_fecha: $f, referencia: $r, huella: $h}')"
    fi
fi

# ── 3. ETL ──────────────────────────────────────────
DW=$DIR/dw
ETL_OK=0
if [[ $HAY_ENTRADA == 1 ]]; then
    paso "3. ETL"
    mkdir -p "$DW"
    inicio=$SECONDS
    if (
        set -e
        cd "$VERSION_DIR/etl_real"
        export VENTAS_TIDY_CSV=$ENTRADA/ventas.csv TERMINAL_SUCURSAL_CSV=$ENTRADA/sucursales.csv \
               INVENTARIO_XLSX=$ENTRADA/inventario.xlsx INVENTARIO_FECHA=$INV_FECHA ETL_SALIDA_DIR=$DW
        "$PY" construir_dim_tiempo.py
        "$PY" construir_dim_sucursal.py
        "$PY" clasificar_productos.py
        "$PY" construir_dim_producto.py --completo
        "$PY" validar_inventario.py
        "$PY" construir_dim_producto.py
        "$PY" simular_proveedores.py
        "$PY" construir_dim_evento.py
        "$PY" construir_fact_ventas.py
        "$PY" construir_fact_inventario_real.py
    ) > "$DIR/etl.log" 2>&1; then
        # Las exclusiones las escribe el ETL junto a su código; se comparan con el resto
        cp "$VERSION_DIR/etl_real/productos_excluidos.csv" "$DW/"
        ETL_OK=1
        segundos=$((SECONDS - inicio))
        sumas=$REPO/scripts/tareas/referencia/$REFERENCIA.sha256
        if [[ -n $REFERENCIA && -f $sumas ]]; then
            iguales=$(cd "$DW" && sha256sum -c "$sumas" 2>/dev/null | grep -c ': OK$')
            total=$(grep -c . "$sumas")
            distintos=$(cd "$DW" && sha256sum -c "$sumas" 2>/dev/null | grep -v ': OK$' | cut -d: -f1 | jq -Rsc 'split("\n") | map(select(. != ""))')
            estado=$([[ $iguales == "$total" ]] && echo igual || echo distinto)
            [[ $estado == igual ]] || FALLAS=$((FALLAS + 1))
            echo "ETL en $segundos s: $iguales de $total archivos iguales a la referencia"
            anotar etl "$(jq -n --arg e "$estado" --argjson i "$iguales" --argjson t "$total" --argjson s "$segundos" \
                --argjson d "$distintos" '{estado: $e, iguales: $i, total: $t, segundos: $s, distintos: $d}')"
        else
            echo "ETL en $segundos s, sin referencia para comparar"
            anotar etl "$(jq -n --argjson s "$segundos" '{estado: "ok", segundos: $s, referencia: null}')"
        fi
    else
        fallo etl "el ETL no terminó (etl.log, últimas líneas: $(tail -n 2 "$DIR/etl.log" | tr '\n' ' ' | cut -c1-200))"
    fi
fi

# ── 4. Bodega de prueba ─────────────────────────────
# La huella completa (scripts/bd/huella.sql) menos H6, la suma de los hashes de las filas: incluye las claves
# internas (id_*), que en una carga desde cero no son las de producción, cargada durante meses. Lo demás, del
# esquema a la vista que lee el servicio de pronóstico, debe coincidir (comprobado en local el 9-dic)
EXCLUIR_HUELLA=${EXCLUIR_HUELLA:-H6}
BODEGA_OK=0
if [[ $ETL_OK == 1 ]]; then
    paso "4. Bodega de prueba"
    pw=$(openssl rand -hex 16)
    docker rm -f bodega-prueba >/dev/null 2>&1 || true
    if docker run -d --name bodega-prueba -e POSTGRES_DB=inventaio -e POSTGRES_USER=inventaio_user \
            -e POSTGRES_PASSWORD="$pw" -p 127.0.0.1:55432:5432 postgres:16-alpine >/dev/null; then
        for _ in $(seq 60); do docker exec bodega-prueba pg_isready -q -U inventaio_user -d inventaio && break; sleep 2; done
        if (
            set -e
            cd "$VERSION_DIR"
            export BD_RED=container:bodega-prueba PGHOST=localhost PGPORT=5432 PGUSER=inventaio_user PGPASSWORD=$pw \
                   PGDATABASE=inventaio
            bash scripts/bd/migrar.sh
            (cd etl_real && ETL_SALIDA_DIR=$DW DATABASE_URL=postgresql://inventaio_user:$pw@127.0.0.1:55432/inventaio \
                "$PY" cargar_postgres.py)
            # shellcheck source=/dev/null
            source scripts/bd/comun.sh
            huella "$DIR/huella-prueba.txt"
        ) > "$DIR/bodega.log" 2>&1; then
            # Cargada: queda viva para la calibración (paso 5b), que la borra
            BODEGA_OK=1
            BODEGA_URL=postgresql+psycopg2://inventaio_user:$pw@127.0.0.1:55432/inventaio
        fi
        if [[ $BODEGA_OK == 1 ]] && s3 cp "s3://$TAREAS_BUCKET_BD/volcados/produccion-inicial/huella.txt" "$DIR/huella-produccion.txt"; then
            comparar() { grep -v -E "^($(tr ' ' '|' <<< "$EXCLUIR_HUELLA")) " "$1" | sort; }
            distintas=$(diff <(comparar "$DIR/huella-produccion.txt") <(comparar "$DIR/huella-prueba.txt") \
                | grep '^[<>]' | cut -c3- | cut -d'|' -f1 | sort -u | jq -Rsc 'split("\n") | map(select(. != ""))')
            n=$(comparar "$DIR/huella-produccion.txt" | grep -c .)
            if [[ $distintas == "[]" ]]; then estado=igual; else estado=distinta; FALLAS=$((FALLAS + 1)); fi
            echo "Huella de la bodega de prueba: $estado ($n comprobaciones; sin $EXCLUIR_HUELLA)"
            anotar bodega "$(jq -n --arg e "$estado" --argjson n "$n" --arg x "$EXCLUIR_HUELLA" --argjson d "$distintas" \
                '{estado: $e, comprobaciones: $n, excluidas: $x, distintas: $d}')"
        elif [[ $BODEGA_OK == 1 ]]; then
            fallo bodega "la bodega de prueba cargó, pero no se pudo bajar la huella de producción"
        else
            fallo bodega "la carga de la bodega de prueba falló (bodega.log)"
        fi
        [[ $BODEGA_OK == 1 ]] || docker rm -f bodega-prueba >/dev/null 2>&1 || true
    else
        fallo bodega "no arrancó el PostgreSQL temporal"
    fi
fi

# ── 5. Reentrenamiento ──────────────────────────────
if [[ $ETL_OK == 1 && $REENTRENAR == 1 ]]; then
    paso "5. Reentrenamiento"
    mlflow_arrancar
    inicio=$SECONDS
    MLFLOW_TRACKING_URI=http://127.0.0.1:$PUERTO MLFLOW_DISABLE_AGENT_HINT=1 PYTHONUNBUFFERED=1 \
        "$PY" "$VERSION_DIR/notebooks/reentrenar_nivel1.py" --dw "$DW" --repo "$VERSION_DIR" --base HEAD \
        > "$DIR/reentrenamiento.log" 2>&1
    codigo=$?
    segundos=$((SECONDS - inicio))
    linea=$(grep 'corrida terminada' "$DIR/reentrenamiento.log" | tail -n 1)
    estado=$(sed -n "s/.*'estado': '\([^']*\)'.*/\1/p" <<< "$linea")
    regla=$(sed -n "s/.*'regla': '\([^']*\)'.*/\1/p" <<< "$linea")
    if [[ $codigo == 0 && -n $estado ]]; then
        echo "Reentrenamiento en $segundos s: $estado${regla:+ ($regla)}"
        anotar reentrenamiento "$(jq -n --arg e "$estado" --arg r "$regla" --argjson s "$segundos" \
            '{estado: $e, regla: $r, segundos: $s}')"
        if [[ $estado == promovible ]]; then
            rama=$(git -C "$REPO" for-each-ref --sort=-committerdate --format='%(refname:short)' 'refs/heads/reentrenamiento/*' | head -n 1)
            mkdir -p "$DIR/candidato"
            git -C "$REPO" archive "$rama" models | tar -x -C "$DIR/candidato"
            s3 cp --recursive "$DIR/candidato/" "s3://$TAREAS_BUCKET/candidatos/$FECHA/"
            echo "Candidato $rama en s3://…/candidatos/$FECHA/: una persona abre el PR (docs/INV-69-guia-produccion.md)"
            anotar candidato "$(texto "candidatos/$FECHA")"
        fi
    else
        fallo reentrenamiento "salió con $codigo (reentrenamiento.log)"
    fi
fi

# ── 5b. Calibración del pronóstico (INV-73) ─────────
# El comando del servicio de pronóstico con el código del tag de producción, contra la bodega de prueba (la de producción
# cargada desde cero). Solo calcula cuando cambian los datos, el modelo o los lotes guardados; si no, devuelve el último
# resultado. En cada corrida publica en CloudWatch los grupos fuera de tolerancia del último resultado
if [[ $BODEGA_OK == 1 ]]; then
    paso "5b. Calibración del pronóstico"
    if [[ ! -f $VERSION_DIR/ml_service/prediccion/calibracion.py ]]; then
        echo "El tag $tag no trae la calibración (INV-73): se omite"
        anotar calibracion '{"estado": "no disponible en la versión"}'
    else
        mlflow_arrancar
        GUARDADAS=$T/predicciones
        mkdir -p "$GUARDADAS"
        s3 sync "s3://$TAREAS_BUCKET_BD/predicciones/" "$GUARDADAS/" \
            || echo "AVISO: no se pudieron bajar los lotes guardados; se calcula con las predicciones reconstruidas"
        if (
            cd "$VERSION_DIR/ml_service"
            export CALIBRACION_BD=$BODEGA_URL MODELOS_DIR=$VERSION_DIR/models MLFLOW_DISABLE_AGENT_HINT=1 PYTHONUNBUFFERED=1
            "$PY" -m prediccion.calibracion --mlflow "http://127.0.0.1:$PUERTO" --salida "$DIR/calibracion.json" \
                --guardadas "$GUARDADAS" ${SIMULAR_CAL:+--simular-descalibracion "$SIMULAR_CAL"}
        ) > "$DIR/calibracion.log" 2>&1; then
            grep -E '^(calibración|sin datos nuevos)' "$DIR/calibracion.log" | tail -n 1
            anotar calibracion "$(jq '{estado, fuente, fuera, mes_evaluado, reutilizado, simulada, run_id,
                acciones: [.acciones[].rama]}' "$DIR/calibracion.json")"
            if [[ ${TAREAS_PUBLICAR:-1} == 1 ]]; then
                aws cloudwatch put-metric-data --region "$REGION" --namespace InventAIo/Tareas \
                    --metric-name CalibracionGruposFuera --unit None --value "$(jq .fuera "$DIR/calibracion.json")" \
                    || echo "AVISO: no se pudo publicar la calibración en CloudWatch"
            fi
        else
            fallo calibracion "salió con error (calibracion.log: $(tail -n 2 "$DIR/calibracion.log" | tr '\n' ' ' | cut -c1-200))"
        fi
    fi
fi
mlflow_detener
docker rm -f bodega-prueba >/dev/null 2>&1 || true

# ── 6. Deriva ───────────────────────────────────────
if [[ $ETL_OK == 1 ]]; then
    paso "6. Deriva"
    publicar=--publicar
    [[ ${TAREAS_PUBLICAR:-1} == 0 ]] && publicar=""
    if "$PY" "$REPO/scripts/tareas/deriva.py" --dw "$DW" --salida "$DIR/deriva.json" $publicar \
            ${SIMULAR:+--simular "$SIMULAR"} 2>&1 | tail -n 1; then
        anotar deriva "$(jq '{nivel, psi_maxima, variable_maxima, variables: (.variables | map_values(.psi))}' "$DIR/deriva.json")"
    else
        fallo deriva "deriva.py falló"
    fi
fi

# ── 7. Resumen ──────────────────────────────────────
paso "7. Resumen"
anotar fallas "$FALLAS"
jq . "$RESUMEN"
s3 cp "$RESUMEN" "s3://$TAREAS_BUCKET/resultados/$FECHA/resumen.json"
for f in corrida.log etl.log bodega.log reentrenamiento.log calibracion.log calibracion.json deriva.json; do
    [[ -f $DIR/$f ]] && s3 cp "$DIR/$f" "s3://$TAREAS_BUCKET/resultados/$FECHA/$f"
done
mensaje=$(jq -r '"Corrida \(.fecha): \(if .fallas == 0 then "sin fallas" else "\(.fallas) falla(s)" end)\n" +
    "Entrada: \(.entrada.estado // "-")\nETL: \(.etl.estado // "-") (\(.etl.iguales // "-") de \(.etl.total // "-") iguales a la referencia)\n" +
    "Bodega de prueba: \(.bodega.estado // "-")\nReentrenamiento: \(.reentrenamiento.estado // "-")\n" +
    "Calibración: \(.calibracion.estado // "-")" +
    "\(if (.calibracion.acciones // []) != [] then " (acción registrada para \(.calibracion.acciones | join(", ")))" else "" end)" +
    "\(if .calibracion.reutilizado then " (sin datos nuevos)" else "" end)" +
    "\(if .calibracion_simulada then " (simulada)" else "" end)\n" +
    "Deriva: \(.deriva.nivel // "-")\(if .simulada then " (simulada)" else "" end)\n" +
    "Detalle en resultados/\(.fecha)/ del bucket de las tareas."' "$RESUMEN")
aws sns publish --region "$REGION" --topic-arn "$TAREAS_TEMA" --subject "InventAI/o: tareas de la semana" \
    --message "$mensaje" >/dev/null || echo "AVISO: no se pudo avisar por SNS"
# En la máquina se conservan las 4 últimas corridas
{ ls -1dt "$T"/corridas/*/ 2>/dev/null || true; } | tail -n +5 | xargs -r rm -rf --
echo "Listo: $FALLAS falla(s)"
[[ $FALLAS == 0 ]]
