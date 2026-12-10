variable "tipo_instancia" {
  description = "La máquina de producción: t3.medium como staging (P3); t3.large si la memoria libre baja del 25 %"
  type        = string
  default     = "t3.medium"
}

variable "dominio_origen" {
  description = "Subdominio de DuckDNS para el origen de producción, apuntando a la IP elástica de la salida ip_elastica"
  type        = string
  default     = "inventaio-origen-prod.duckdns.org"
}

variable "version_postgres" {
  description = "Versión mayor de PostgreSQL en RDS: la misma de la imagen de staging. RDS elige la menor más reciente"
  type        = string
  default     = "16"
}

# Estas dos no van en el repositorio. Se ponen en infra/produccion/privado.auto.tfvars (ignorado por git) en
# CloudShell, o OpenTofu las pregunta
variable "correo_avisos" {
  description = "Correo de las alarmas: llegan dos confirmaciones de AWS Notifications (Ohio y N. Virginia)"
  type        = string
  sensitive   = true
}

variable "bucket_volcados" {
  description = "El bucket del traslado de la base (guía de staging, §0): de ahí sale el volcado de la bodega"
  type        = string
}

# ── La máquina de tareas (tareas.tf) ────────────────
variable "tipo_tareas" {
  description = "La máquina de tareas: t3.medium, porque el reentrenamiento llega a 1,74 GiB (medido el 9-dic)"
  type        = string
  default     = "t3.medium"
}

variable "horario_tareas" {
  description = "Cuándo se enciende la máquina de tareas (EventBridge Scheduler, hora de Bogotá): los lunes a las 6:00"
  type        = string
  default     = "cron(0 6 ? * MON *)"
}

variable "tareas_activas" {
  description = "false apaga el horario: la máquina de tareas solo corre a mano"
  type        = bool
  default     = true
}
