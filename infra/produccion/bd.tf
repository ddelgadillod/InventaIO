# ── La bodega en RDS (P17, criterio 1 de INV-69) ────
# PostgreSQL administrado: db.t4g.micro en una zona, cifrado, sin acceso público y protegido contra el borrado. Solo la
# máquina de producción llega a su 5432 (k8s/overlays/produccion: el Service «postgres» apunta a su endpoint). Copias
# automáticas de 7 días con restauración a un punto en el tiempo (criterio 2); el volcado semanal a S3 lo hace la
# máquina (docs/INV-69-guia-produccion.md).

# La VPC por defecto, la misma de la máquina (infra/modulos/ambiente/datos.tf)
data "aws_vpc" "defecto" {
  default = true
}

data "aws_subnets" "defecto" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.defecto.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

# La clave del usuario de la base. Va a Parameter Store con el nombre que lee scripts/desplegar.sh, que la pasa al
# Secret de las aplicaciones: como ya existe, el despliegue no genera otra. Sin símbolos, para que viaje sin escaparse
# en la cadena de conexión. Queda en el estado de OpenTofu, que está cifrado en S3 (P10)
resource "random_password" "postgres" {
  length  = 40
  special = false
}

resource "aws_ssm_parameter" "postgres_password" {
  name        = "/inventaio/produccion/postgres-password"
  description = "Clave del usuario de la base de producción (RDS)"
  type        = "SecureString"
  value       = random_password.postgres.result
}

resource "aws_db_subnet_group" "bodega" {
  name        = "inventaio-produccion"
  description = "InventAI/o produccion: subredes por defecto de la VPC"
  subnet_ids  = data.aws_subnets.defecto.ids
}

resource "aws_security_group" "bodega" {
  name        = "inventaio-produccion-bd"
  description = "InventAI/o produccion: el 5432 de RDS solo desde la maquina"
  vpc_id      = data.aws_vpc.defecto.id
  tags        = { Name = "inventaio-produccion-bd" }
}

resource "aws_vpc_security_group_ingress_rule" "bodega" {
  security_group_id            = aws_security_group.bodega.id
  description                  = "La maquina de produccion (k3s) hacia PostgreSQL"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = module.ambiente.grupo_maquina
}

resource "aws_db_instance" "bodega" {
  identifier     = "inventaio-produccion"
  engine         = "postgres"
  engine_version = var.version_postgres
  instance_class = "db.t4g.micro"

  # 20 GB de gp3 que crecen solos hasta 50 si hace falta
  allocated_storage     = 20
  max_allocated_storage = 50
  storage_type          = "gp3"
  storage_encrypted     = true

  # Los nombres de k8s/base/kustomization.yaml (POSTGRES_DB y POSTGRES_USER): el esquema lo crea la migración de cada
  # despliegue (database/init.sql), nunca el volcado
  db_name  = "inventaio"
  username = "inventaio_user"
  password = random_password.postgres.result

  db_subnet_group_name   = aws_db_subnet_group.bodega.name
  vpc_security_group_ids = [aws_security_group.bodega.id]
  publicly_accessible    = false
  multi_az               = false

  # Copias diarias por 7 días, de 2:00 a 2:30 en Bogotá; el mantenimiento, el domingo de 3:00 a 4:00
  backup_retention_period = 7
  backup_window           = "07:00-07:30"
  maintenance_window      = "sun:08:00-sun:09:00"
  copy_tags_to_snapshot   = true

  # Para borrarla hay que quitar la protección a propósito, y queda una última copia
  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "inventaio-produccion-final"

  auto_minor_version_upgrade   = true
  performance_insights_enabled = false
  tags                         = { Name = "inventaio-produccion" }
}

# scripts/desplegar.sh lo lee y lo pone en el Service «postgres» de la variante de producción
resource "aws_ssm_parameter" "rds_endpoint" {
  name        = "/inventaio/produccion/rds-endpoint"
  description = "Endpoint de la bodega en RDS"
  type        = "String"
  value       = aws_db_instance.bodega.address
}

# ── Alarmas de la base (P14) ────────────────────────
locals {
  alarmas_bd = {
    espacio = {
      descripcion = "RDS con menos de 2 GB libres"
      metrica     = "FreeStorageSpace", estadistica = "Minimum"
      comparacion = "LessThanThreshold", umbral = 2147483648, periodo = 300, periodos = 1
    }
    cpu = {
      descripcion = "CPU de RDS por encima del 80 % durante 15 minutos"
      metrica     = "CPUUtilization", estadistica = "Average"
      comparacion = "GreaterThanThreshold", umbral = 80, periodo = 300, periodos = 3
    }
    memoria = {
      descripcion = "RDS con menos de 64 MB de memoria libre durante 15 minutos"
      metrica     = "FreeableMemory", estadistica = "Average"
      comparacion = "LessThanThreshold", umbral = 67108864, periodo = 300, periodos = 3
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "bodega" {
  for_each = local.alarmas_bd

  alarm_name          = "inventaio-produccion-bd-${each.key}"
  alarm_description   = "InventAI/o produccion: ${each.value.descripcion}"
  namespace           = "AWS/RDS"
  metric_name         = each.value.metrica
  statistic           = each.value.estadistica
  comparison_operator = each.value.comparacion
  threshold           = each.value.umbral
  period              = each.value.periodo
  evaluation_periods  = each.value.periodos
  treat_missing_data  = "notBreaching"
  dimensions          = { DBInstanceIdentifier = aws_db_instance.bodega.identifier }
  alarm_actions       = [module.ambiente.tema_avisos]
  ok_actions          = [module.ambiente.tema_avisos]
}

# ── Vencimiento de los volcados (INV-37 y la regla de INV-34) ────
# El bucket del traslado no lo crea OpenTofu y esta configuración reemplaza la que tenga: desde el 18-dic define todas sus
# reglas, también la que se creó a mano en INV-34 («expirar-volcados»: todo volcados/ a los 30 días), que habría borrado la
# copia inicial de producción hacia el 9-ene-2027.
# - Las copias semanales de producción (scripts/bd/copia_semanal.sh) llevan las tablas de la aplicación, también el historial
#   de Vera: vencen a los 90 días para que una conversación borrada no quede para siempre en S3 (docs/INV-37-requerimientos.md,
#   sección 5).
# - Los volcados de staging (los traslados con fecha, traslado-… y las copias semanales de staging) vencen a los 30 días,
#   como en INV-34.
# - volcados/produccion-inicial/ no vence: de ahí restaura la máquina de tareas su bodega de prueba (decisión 79).
# Los lotes de predicciones (predicciones/) no están en volcados/ y no se tocan. Si el bucket guarda versiones, las
# anteriores se van al día siguiente. Para ver lo que hay: aws s3api get-bucket-lifecycle-configuration --bucket <bucket>
locals {
  vencimiento_volcados = {
    "copias-semanales-90-dias"         = { prefijo = "volcados/produccion-semanal-", dias = 90 }
    "copias-semanales-staging-30-dias" = { prefijo = "volcados/staging-semanal-", dias = 30 }
    "traslados-staging-30-dias"        = { prefijo = "volcados/traslado-", dias = 30 }
    "volcados-con-fecha-30-dias"       = { prefijo = "volcados/2", dias = 30 } # carpetas AAAAMMDD-HHMM de los traslados
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "copias_semanales" {
  bucket = var.bucket_volcados

  dynamic "rule" {
    for_each = local.vencimiento_volcados
    content {
      id     = rule.key
      status = "Enabled"

      filter {
        prefix = rule.value.prefijo
      }

      expiration {
        days = rule.value.dias
      }

      noncurrent_version_expiration {
        noncurrent_days = 1
      }
    }
  }
}
