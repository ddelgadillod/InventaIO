#!/usr/bin/env bash
# InventAI/o — Resumen diario de alertas por push (INV-71, docs/INV-71-requerimientos.md).
#
# Corre `python -m push.resumen` dentro del pod del Core API: a cada usuario suscrito con alertas críticas en su alcance
# le llega «Tienes N alertas críticas en …». En la máquina de producción, como ec2-user (la instala
# despliegue/preparar_k3s.sh con su temporizador, de lunes a sábado a las 13:15 de Bogotá); en staging, a mano:
#   bash scripts/push_resumen.sh            # los domingos no envía
#   bash scripts/push_resumen.sh --forzar   # también en domingo
#
# Sale con 0 si terminó, con 2 si el Core API no quedó listo o si no tiene la clave VAPID.
set -euo pipefail

NAMESPACE=${NAMESPACE:-inventaio}
KUBECTL=${KUBECTL:-kubectl}
# El kubectl de k3s, sin KUBECONFIG, lee /etc/rancher/k3s/k3s.yaml, que solo lee root (como scripts/bd/comun.sh)
if [[ -z ${KUBECONFIG:-} && -r $HOME/.kube/config ]]; then
    export KUBECONFIG=$HOME/.kube/config
fi

# Al encender, el Core API puede estar arrancando
$KUBECTL rollout status -n "$NAMESPACE" deployment/api --timeout=600s >/dev/null \
    || { echo "ERROR: el Core API no quedó listo en 10 minutos" >&2; exit 2; }
exec $KUBECTL exec -n "$NAMESPACE" deployment/api -- python -m push.resumen "$@"
