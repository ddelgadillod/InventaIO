#!/usr/bin/env bash
# InventAI/o — Copia semanal de la base de un ambiente en k3s a S3 (INV-69, tarea 4 y criterio 2).
#
# Las copias automáticas de RDS guardan 7 días con restauración a un punto en el tiempo. Esta suma una copia fuera de
# RDS, en el bucket del traslado: si se borrara la instancia o su región, la bodega y los usuarios se reponen con
# restaurar_staging.sh. En la máquina, como ec2-user (la instala despliegue/preparar_k3s.sh con su temporizador, los
# domingos a las 3:00 de Bogotá):
#   bash scripts/bd/copia_semanal.sh
#
# Vuelca dw y app (INCLUIR_APP=1 de volcar.sh) con el pod de herramientas y los scripts del tag desplegado, y sube el
# volcado, sus sumas y la huella a s3://<bucket>/volcados/<ambiente>-semanal-<AAAAMMDD-HHMM>/, cifrados en el bucket.
# La huella con valores (huella-detalle.txt) se queda en la máquina. En la máquina se conservan las 2 últimas copias.
# Para reponer una, con los usuarios que tenía: restaurar_staging.sh --recargar <ambiente>-semanal-<fecha>.
# Sale con 0 si subió la copia y con 2 si hubo un error.
set -euo pipefail

BASE=${INVENTAIO_BASE:-/opt/inventaio}
REGION=${AWS_REGION:-us-east-2}

fallar() { echo "ERROR: $*" >&2; exit 2; }

ambiente=$(cat "$BASE/estado/ambiente" 2>/dev/null) || fallar "falta $BASE/estado/ambiente (lo escribe preparar_k3s.sh)"
actual=$(cat "$BASE/estado/actual" 2>/dev/null) || fallar "no hay un tag desplegado"
RAIZ=$BASE/versiones/$actual
[[ -f $RAIZ/scripts/bd/volcar.sh ]] || fallar "el tag $actual no trae scripts/bd/volcar.sh"
bucket=$(aws ssm get-parameter --region "$REGION" --name "/inventaio/$ambiente/bucket-volcados" \
    --query Parameter.Value --output text 2>/dev/null) || bucket=""
[[ -n $bucket ]] || fallar "falta /inventaio/$ambiente/bucket-volcados en Parameter Store (lo crea infra/)"

fecha=$(date +%Y%m%d-%H%M)
carpeta=$BASE/volcados/semanal-$fecha
mkdir -p "$BASE/volcados"

# shellcheck source=/dev/null
source "$RAIZ/scripts/bd/comun.sh"
herramientas_k8s "$RAIZ/k8s/plantillas/bd-herramientas.yaml"

echo "== Volcado de dw y app ($actual)"
INCLUIR_APP=1 bash "$RAIZ/scripts/bd/volcar.sh" "$carpeta" >/dev/null

destino=$ambiente-semanal-$fecha
echo "== Subida a s3://…/volcados/$destino/"
for archivo in dw.dump dw.dump.sha256 app.dump app.dump.sha256 huella.txt; do
    aws s3 cp --only-show-errors --region "$REGION" --sse AES256 "$carpeta/$archivo" \
        "s3://$bucket/volcados/$destino/$archivo" || fallar "no se pudo subir $archivo"
done

{ ls -1dt "$BASE"/volcados/semanal-* 2>/dev/null || true; } | tail -n +3 | xargs -r rm -rf --
echo "Listo: volcados/$destino ($(du -sh "$carpeta" | cut -f1))"
