#!/usr/bin/env bash
# InventAI/o — Chequeo de salud de producción (INV-69, criterio 5), desde la propia máquina y por CloudFront.
#
# Pide /api/health por la dirección pública, como lo haría una persona: sale a internet, entra por CloudFront, pasa
# por Caddy y llega al Core API. Publica en CloudWatch (Ohio) la métrica InventAIo/Salud · Disponible con 1 si
# responde «ok» y 0 si no. La alarma inventaio-produccion-salud-api (infra/produccion/salud.tf) avisa por correo si
# falla 3 minutos seguidos, y también si la métrica deja de llegar: así avisa además si la máquina se cae.
#
# Reemplaza el chequeo de Route 53: sus métricas solo existen en N. Virginia, y la política de la organización de la
# cuenta no deja crear recursos allí. Lo corre cada minuto el temporizador inventaio-salud (lo instala
# despliegue/preparar_k3s.sh solo en producción). Ver qué hizo: journalctl -u inventaio-salud
# Sale con 0 si publicó la métrica (aunque sea 0) y con 2 si no pudo.
set -uo pipefail

BASE=${INVENTAIO_BASE:-/opt/inventaio}
REGION=${AWS_REGION:-us-east-2}
export AWS_PAGER=""

fallar() { echo "ERROR: $*" >&2; exit 2; }

ambiente=$(cat "$BASE/estado/ambiente" 2>/dev/null) || fallar "falta $BASE/estado/ambiente (lo escribe preparar_k3s.sh)"
url=$(aws ssm get-parameter --region "$REGION" --name "/inventaio/$ambiente/url-publica" \
    --query Parameter.Value --output text 2>/dev/null)
[[ $url == https://* ]] || fallar "falta /inventaio/$ambiente/url-publica en Parameter Store (lo crea infra/)"

valor=0
if respuesta=$(curl -fsS --max-time 10 "$url/api/health" 2>&1) && grep -Eq '"status" *: *"ok"' <<<"$respuesta"; then
    valor=1
else
    # Solo se escribe cuando falla, para no llenar el diario con una línea por minuto
    echo "/api/health no responde por CloudFront: $(tr -s '\n' ' ' <<<"${respuesta:0:200}")"
fi

aws cloudwatch put-metric-data --region "$REGION" --namespace InventAIo/Salud --metric-name Disponible \
    --dimensions "Ambiente=$ambiente" --value "$valor" --unit Count \
    || fallar "no se pudo publicar la métrica"
