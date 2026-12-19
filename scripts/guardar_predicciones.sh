#!/usr/bin/env bash
# InventAI/o — Guardado semanal de las predicciones servidas en S3 (INV-73, docs/INV-73-requerimientos.md).
#
# Pide al servicio de pronóstico el lote de lo que sirve hoy para todos los pares (GET /api/predicciones/lote, calculado
# por el proceso que ya sirve, con sus modelos y su bodega) y lo sube cifrado a
# s3://<bucket de la bodega>/predicciones/<AAAA-MM-DD>.csv.gz. La corrida mensual de la calibración
# (scripts/tareas/corrida.sh) lo compara con lo vendido cuando lleguen las ventas de su ventana.
#
# En la máquina de producción, como ec2-user (la instala despliegue/preparar_k3s.sh con su temporizador, los lunes a las
# 13:10 de Bogotá, recién encendida producción, con el proceso del servicio fresco):
#   bash scripts/guardar_predicciones.sh
#
# El lote lleva códigos y sucursales: no se imprime y el archivo temporal se borra al salir. Sale con 0 si subió el lote
# y con 2 si hubo un error.
set -euo pipefail

BASE=${INVENTAIO_BASE:-/opt/inventaio}
REGION=${AWS_REGION:-us-east-2}
NAMESPACE=${NAMESPACE:-inventaio}
KUBECTL=${KUBECTL:-kubectl}
# El kubectl de k3s, sin KUBECONFIG, lee /etc/rancher/k3s/k3s.yaml, que solo lee root (como scripts/bd/comun.sh)
if [[ -z ${KUBECONFIG:-} && -r $HOME/.kube/config ]]; then
    export KUBECONFIG=$HOME/.kube/config
fi

fallar() { echo "ERROR: $*" >&2; exit 2; }

ambiente=$(cat "$BASE/estado/ambiente" 2>/dev/null) || fallar "falta $BASE/estado/ambiente (lo escribe preparar_k3s.sh)"
bucket=$(aws ssm get-parameter --region "$REGION" --name "/inventaio/$ambiente/bucket-volcados" \
    --query Parameter.Value --output text 2>/dev/null) || bucket=""
[[ -n $bucket ]] || fallar "falta /inventaio/$ambiente/bucket-volcados en Parameter Store (lo crea infra/)"

# Si la máquina estaba apagada, el temporizador corre al encender: el servicio puede estar arrancando
$KUBECTL rollout status -n "$NAMESPACE" deployment/ml-service --timeout=600s >/dev/null \
    || fallar "el servicio de pronóstico no quedó listo en 10 minutos"

fecha=$(TZ=America/Bogota date +%Y-%m-%d)
lote=$(mktemp)
trap 'rm -f "$lote"' EXIT

echo "== Lote de las predicciones servidas ($fecha)"
# Un cliente mínimo dentro del pod: el cálculo lo hace el proceso del servicio, no un segundo proceso con las series
# de todos los pares (no cabría en el límite de memoria del pod)
$KUBECTL exec -n "$NAMESPACE" deployment/ml-service -- python -c '
import sys, urllib.request
with urllib.request.urlopen("http://127.0.0.1:8001/api/predicciones/lote", timeout=600) as r:
    sys.stdout.buffer.write(r.read())
' > "$lote" || fallar "el servicio de pronóstico no entregó el lote"
gzip -t "$lote" 2>/dev/null || fallar "el lote no es un CSV comprimido válido"
pares=$(gzip -cd "$lote" | tail -n +2 | wc -l)
[[ $pares -gt 0 ]] || fallar "el lote llegó vacío"

echo "== Subida a s3://…/predicciones/$fecha.csv.gz"
aws s3 cp --only-show-errors --region "$REGION" --sse AES256 "$lote" "s3://$bucket/predicciones/$fecha.csv.gz" \
    || fallar "no se pudo subir el lote"
echo "Listo: predicciones/$fecha.csv.gz ($pares pares)"
