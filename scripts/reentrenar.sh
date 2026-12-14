#!/usr/bin/env bash
# InventAI/o — Reentrenamiento programado de los modelos de pronóstico (INV-62). Lo dispara el temporizador de
# systemd de usuario (scripts/instalar_reentrenamiento.sh); también se puede correr a mano.
#
# Configuración en ~/.config/inventaio/reentrenamiento.env (la crea el instalador):
#   REENTRENAMIENTO_DW     carpeta del DW en CSV con los datos al día (salida del ETL)
#   REENTRENAMIENTO_REPO   repositorio de git (por defecto, el de este script)
#   REENTRENAMIENTO_BASE   rama de la que salen el código, los modelos vigentes y la rama del candidato
#                          (por defecto origin/develop: si es de un remoto, se trae de GitHub antes de empezar)
#   PYTHON                 intérprete con lightgbm y mlflow (por defecto ~/venvs/inventaio/bin/python)
# Corre desde una copia temporal de la base (git worktree), no desde lo que tenga abierto el repositorio: una rama a
# medias cambiaría la receta o la referencia. Arranca MLflow si no corre. Sale con el código del reentrenamiento: 0 (sin datos nuevos, rechazado o promovible),
# 1 (error) o 2 (MLflow no responde); con 1 o 2 la unidad de systemd queda en «failed».
set -euo pipefail

CONFIG="${REENTRENAMIENTO_CONFIG:-$HOME/.config/inventaio/reentrenamiento.env}"
# shellcheck disable=SC1090
[[ -f "$CONFIG" ]] && source "$CONFIG"
RAIZ=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
REPO="${REENTRENAMIENTO_REPO:-$RAIZ}"
BASE="${REENTRENAMIENTO_BASE:-origin/develop}"
PYTHON="${PYTHON:-$HOME/venvs/inventaio/bin/python}"
REGISTROS="${REENTRENAMIENTO_REGISTROS:-$HOME/.local/state/inventaio/reentrenamiento}"
: "${REENTRENAMIENTO_DW:?falta REENTRENAMIENTO_DW en $CONFIG}"
export MLFLOW_TRACKING_URI="${MLFLOW_TRACKING_URI:-http://127.0.0.1:5000}" MLFLOW_DISABLE_AGENT_HINT=1 PYTHONUNBUFFERED=1

mkdir -p "$REGISTROS"
REGISTRO="$REGISTROS/$(date +%Y%m%d-%H%M).log"
{ ls -1t "$REGISTROS"/*.log 2>/dev/null || true; } | tail -n +13 | xargs -r rm --      # se conservan los 12 últimos registros

{
  echo "== reentrenamiento $(date -Is) · repo $REPO · DW $REENTRENAMIENTO_DW"
  bash "$RAIZ/scripts/mlflow_wsl.sh" iniciar || echo "MLflow no arrancó: el reentrenamiento fallará de forma visible"
} 2>&1 | tee -a "$REGISTRO"

remoto="${BASE%%/*}"
if [[ "$BASE" == */* ]] && git -C "$REPO" remote | grep -qx "$remoto"; then
  git -C "$REPO" fetch --quiet "$remoto" "${BASE#*/}" >>"$REGISTRO" 2>&1 \
    || echo "No se pudo traer $BASE: se usa la última copia local" | tee -a "$REGISTRO"
fi
CODIGO=$(mktemp -d "${TMPDIR:-/tmp}/reentrenamiento-base-XXXXXX")
trap 'git -C "$REPO" worktree remove --force "$CODIGO" >/dev/null 2>&1 || true; rm -rf "$CODIGO"' EXIT
if ! git -C "$REPO" worktree add --quiet --detach "$CODIGO" "$BASE" >>"$REGISTRO" 2>&1; then
  echo "== fin $(date -Is) · código 1 · no se pudo abrir la base $BASE · registro $REGISTRO" | tee -a "$REGISTRO"
  exit 1
fi
echo "== base $BASE · $(git -C "$CODIGO" log -1 --format='%h %s')" | tee -a "$REGISTRO"

set +e
"$PYTHON" "$CODIGO/notebooks/reentrenar_nivel1.py" --dw "$REENTRENAMIENTO_DW" --repo "$CODIGO" --base "$BASE" 2>&1 | tee -a "$REGISTRO"
codigo=${PIPESTATUS[0]}
set -e
echo "== fin $(date -Is) · código $codigo · registro $REGISTRO" | tee -a "$REGISTRO"
exit "$codigo"
