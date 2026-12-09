#!/usr/bin/env bash
# InventAI/o — Prueba de restauración de RDS en una base aparte (INV-69, tarea 4 y caso de prueba «Restauración»).
#
# Compara la huella de 10 comprobaciones (scripts/bd/huella.sql y el informe de test-dw-real) de la base de producción
# con la de una copia restaurada en otra instancia de RDS: pasa si son iguales. La copia la crea y la borra la persona
# responsable en CloudShell (docs/INV-69-guia-produccion.md, «Probar la restauración»); usa el mismo usuario, la misma
# clave y el mismo grupo de seguridad, así que el pod de herramientas llega a ella sin más permisos. En la máquina de
# producción, como ec2-user:
#   bash scripts/bd/probar_restauracion.sh <endpoint de la copia>
#
# No escribe en ninguna de las dos bases. Deja las dos huellas en /opt/inventaio/volcados/prueba-restauracion-<fecha>/.
# Sale con 0 si coinciden, con 1 si no y con 2 si hubo un error.
set -euo pipefail

BASE=${INVENTAIO_BASE:-/opt/inventaio}

fallar() { echo "ERROR: $*" >&2; exit 2; }

[[ $# -eq 1 && $1 =~ ^[a-z0-9.-]+\.rds\.amazonaws\.com$ ]] \
    || fallar "uso: probar_restauracion.sh <endpoint de la copia> (…rds.amazonaws.com)"
COPIA=$1
actual=$(cat "$BASE/estado/actual" 2>/dev/null) || fallar "no hay un tag desplegado"
RAIZ=$BASE/versiones/$actual
carpeta=$BASE/volcados/prueba-restauracion-$(date +%Y%m%d-%H%M)
mkdir -p "$carpeta"

# shellcheck source=/dev/null
source "$RAIZ/scripts/bd/comun.sh"
herramientas_k8s "$RAIZ/k8s/plantillas/bd-herramientas.yaml"

echo "== Huella de producción"
huella "$carpeta/huella-produccion.txt"

# Las mismas herramientas contra la copia: solo cambia el host
pg() {
    $KUBECTL exec -i -n "$BD_NAMESPACE" "$BD_POD" -- env PGOPTIONS="$PGOPTIONS" PGHOST="$COPIA" "$@"
}
echo "== Huella de la copia restaurada"
exigir_conexion
huella "$carpeta/huella-copia.txt"

if diff -q "$carpeta/huella-produccion.txt" "$carpeta/huella-copia.txt" >/dev/null; then
    echo "La copia restaurada coincide con producción: $(wc -l < "$carpeta/huella-copia.txt") comprobaciones iguales"
    exit 0
fi
echo "La copia NO coincide con producción. Diferencias (sin valores del negocio, solo los nombres):"
diff <(cut -d'|' -f1 "$carpeta/huella-produccion.txt") <(cut -d'|' -f1 "$carpeta/huella-copia.txt") || true
diff "$carpeta/huella-produccion.txt" "$carpeta/huella-copia.txt" | grep -c '^[<>]' | xargs echo "líneas distintas:"
exit 1
