#!/usr/bin/env bash
# InventAI/o — Prepara la máquina de tareas (INV-69, infra/produccion/tareas.tf): Amazon Linux 2023 con
#   - 4 GB de swap (el reentrenamiento llega a 1,74 GiB y el ETL lee un CSV de cientos de MB);
#   - git, jq, Docker (el PostgreSQL temporal de la bodega de prueba) y Python 3.11;
#   - el entorno de Python de scripts/tareas/requirements.txt en /opt/inventaio/tareas/venv;
#   - el servicio inventaio-tareas, que corre scripts/tareas/corrida.sh en cada arranque y apaga la máquina.
#
# Lo corre el primer arranque (infra/produccion/tareas.sh.tftpl), como root, después de clonar el repositorio. Es
# idempotente: se puede repetir desde Session Manager:
#   sudo bash /opt/inventaio/repo/despliegue/preparar_tareas.sh
# Al final corre la primera corrida, que sin entrada termina enseguida y apaga la máquina.
set -euo pipefail

BASE=/opt/inventaio
T=$BASE/tareas
REPO=$BASE/repo
USUARIO=ec2-user

[[ $EUID -eq 0 ]] || { echo "ERROR: se corre como root (sudo)" >&2; exit 2; }
[[ -f $REPO/scripts/tareas/corrida.sh ]] || { echo "ERROR: falta el clon en $REPO" >&2; exit 2; }

echo "== Swap de 4 GB"
if ! swapon --show=NAME --noheadings | grep -q /swapfile; then
    [[ -f /swapfile ]] || { fallocate -l 4G /swapfile; chmod 600 /swapfile; mkswap /swapfile >/dev/null; }
    swapon /swapfile
    grep -q '^/swapfile ' /etc/fstab || echo '/swapfile swap swap defaults 0 0' >> /etc/fstab
fi

echo "== Paquetes"
dnf install -y -q git jq docker python3.11 python3.11-pip
systemctl enable --now docker >/dev/null
usermod -aG docker "$USUARIO"

echo "== Entorno de Python"
install -d -o "$USUARIO" -g "$USUARIO" -m 755 "$T" "$T/corridas" "$T/mlflow"
[[ -x $T/venv/bin/python ]] || sudo -u "$USUARIO" python3.11 -m venv "$T/venv"
sudo -u "$USUARIO" "$T/venv/bin/pip" install -q --upgrade pip
sudo -u "$USUARIO" "$T/venv/bin/pip" install -q -r "$REPO/scripts/tareas/requirements.txt"
sha256sum < "$REPO/scripts/tareas/requirements.txt" | cut -d' ' -f1 > "$T/venv/.requisitos"
chown "$USUARIO:$USUARIO" "$T/venv/.requisitos"

echo "== Imagen de PostgreSQL para la bodega de prueba"
docker pull -q postgres:16-alpine >/dev/null

echo "== Servicio de cada arranque"
install -m 644 "$REPO/despliegue/systemd/inventaio-tareas.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable inventaio-tareas.service 2>/dev/null

echo "== Listo: $(free -m | awk '/^Mem:/ { print $7 " MB disponibles de " $2 }') · swap $(free -m | awk '/^Swap:/ { print $2 " MB" }')"
if [[ ! -e $T/no-apagar ]]; then
    echo "Primera corrida (sin entrada termina enseguida y apaga la máquina)"
    systemctl start --no-block inventaio-tareas.service
fi
