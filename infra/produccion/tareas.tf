# ── La máquina de tareas (INV-69, tareas 10 a 15; MLOps de la Actividad 15 del Taller 3) ────
# Una t3.medium que EventBridge enciende cada semana: valida el ETL en la nube con los datos ya cargados, reentrena con
# la regla de promoción vigente y registra en MLflow, mide la deriva y se apaga sola (scripts/tareas/corrida.sh).
# El pico medido del reentrenamiento es de 1,74 GiB, así que una t3.small no alcanza (9-dic).
#
# Sin NAT (decisión del usuario del 4-dic): va en una subred pública con IP pública solo mientras está encendida y sin
# puertos de entrada, y S3 va por el punto de acceso gratuito de la VPC. Nunca escribe en la RDS: la bodega de prueba
# es un PostgreSQL temporal dentro de la máquina, y la huella de producción la lee del volcado validado.
# Lleva la etiqueta Ambiente=produccion-tareas: «Desplegar» busca la máquina por Ambiente=produccion y debe haber una.

data "aws_caller_identity" "cuenta" {}

data "aws_ssm_parameter" "ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

# La tabla de rutas principal de la VPC por defecto: la usan sus subredes por defecto, las de las dos máquinas
data "aws_route_table" "principal" {
  vpc_id = data.aws_vpc.defecto.id
  filter {
    name   = "association.main"
    values = ["true"]
  }
}

locals {
  tareas_bucket = "inventaio-produccion-tareas-${data.aws_caller_identity.cuenta.account_id}"
  tareas_subred = sort(data.aws_subnets.defecto.ids)[0]
  # La huella de la bodega restaurada en producción (docs/INV-69-guia-produccion.md, paso 2): contra ella se compara
  # el ETL de la nube
  tareas_huella = "arn:aws:s3:::${var.bucket_volcados}/volcados/produccion-inicial/huella.txt"
}

# ── S3 sin NAT ──────────────────────────────────────
# Punto de acceso de tipo gateway: no cobra por hora ni por dato. El tráfico a S3 de la región sale por él, también el
# de staging, que vive en la misma VPC
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = data.aws_vpc.defecto.id
  service_name      = "com.amazonaws.us-east-2.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [data.aws_route_table.principal.id]
  tags              = { Name = "inventaio-s3" }
}

# ── El bucket de las tareas ─────────────────────────
#   entrada/       los insumos del ETL (ventas, sucursales e inventario) y entrada.json, que los describe
#   referencia/    las sumas de los CSV del ETL de referencia (el DW al 30-sep-2026)
#   resultados/    el resumen y el registro de cada corrida
#   mlflow/        los artefactos de MLflow; registro/ guarda la base de MLflow de la máquina después de cada corrida
#   candidatos/    los modelos de un candidato que pasó la regla, con sus huellas: una persona abre el PR
resource "aws_s3_bucket" "tareas" {
  bucket = local.tareas_bucket
  tags   = { Name = "inventaio-produccion-tareas" }
}

resource "aws_s3_bucket_public_access_block" "tareas" {
  bucket                  = aws_s3_bucket.tareas.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "tareas" {
  bucket = aws_s3_bucket.tareas.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "tareas" {
  bucket = aws_s3_bucket.tareas.id
  rule {
    id     = "subidas-incompletas"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

resource "aws_s3_bucket_policy" "tareas" {
  bucket = aws_s3_bucket.tareas.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "SoloHTTPS"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.tareas.arn, "${aws_s3_bucket.tareas.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# ── El rol de la máquina de tareas ──────────────────
resource "aws_iam_role" "tareas" {
  name        = "inventaio-produccion-tareas"
  description = "InventAI/o produccion: la maquina de tareas semanal (ETL, reentrenamiento, MLflow y deriva)"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_instance_profile" "tareas" {
  name = aws_iam_role.tareas.name
  role = aws_iam_role.tareas.name
}

# Session Manager: para entrar, correrla a mano y abrir MLflow por un túnel, sin el 22
resource "aws_iam_role_policy_attachment" "tareas_ssm" {
  role       = aws_iam_role.tareas.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "tareas" {
  name = "inventaio-produccion-tareas"
  role = aws_iam_role.tareas.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "LeerEntradaYReferencia"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = ["${aws_s3_bucket.tareas.arn}/entrada/*", "${aws_s3_bucket.tareas.arn}/referencia/*"]
      },
      {
        Sid      = "EscribirResultados"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = [for p in ["resultados", "mlflow", "candidatos"] : "${aws_s3_bucket.tareas.arn}/${p}/*"]
      },
      {
        Sid      = "ListarElBucket"
        Effect   = "Allow"
        Action   = "s3:ListBucket"
        Resource = aws_s3_bucket.tareas.arn
      },
      {
        # Solo la huella de la bodega de producción: nunca la base
        Sid      = "HuellaDeProduccion"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = local.tareas_huella
      },
      {
        # INV-73: los lotes de las predicciones servidas que guarda la máquina de producción cada lunes, para la
        # calibración. Solo lectura y solo ese prefijo
        Sid      = "PrediccionesGuardadas"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "arn:aws:s3:::${var.bucket_volcados}/predicciones/*"
      },
      {
        Sid       = "ListarPredicciones"
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = "arn:aws:s3:::${var.bucket_volcados}"
        Condition = { StringLike = { "s3:prefix" = ["predicciones/*"] } }
      },
      {
        # El tag desplegado en producción: la máquina corre el código de esa misma versión
        Sid      = "VersionDeProduccion"
        Effect   = "Allow"
        Action   = "ssm:GetParameter"
        Resource = "arn:aws:ssm:us-east-2:${data.aws_caller_identity.cuenta.account_id}:parameter/inventaio/produccion/tag-actual"
      },
      {
        Sid       = "MetricasDeLasTareas"
        Effect    = "Allow"
        Action    = "cloudwatch:PutMetricData"
        Resource  = "*"
        Condition = { StringEquals = { "cloudwatch:namespace" = "InventAIo/Tareas" } }
      },
      {
        Sid      = "AvisarElResultado"
        Effect   = "Allow"
        Action   = "sns:Publish"
        Resource = module.ambiente.tema_avisos
      },
    ]
  })
}

# ── La máquina ──────────────────────────────────────
resource "aws_security_group" "tareas" {
  name        = "inventaio-produccion-tareas"
  description = "InventAI/o produccion: maquina de tareas, sin puertos de entrada"
  vpc_id      = data.aws_vpc.defecto.id
  tags        = { Name = "inventaio-produccion-tareas" }
}

resource "aws_vpc_security_group_egress_rule" "tareas" {
  security_group_id = aws_security_group.tareas.id
  description       = "Salida: paquetes, GitHub, S3, Parameter Store, CloudWatch y SNS"
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_instance" "tareas" {
  ami                                  = data.aws_ssm_parameter.ami.insecure_value
  instance_type                        = var.tipo_tareas
  subnet_id                            = local.tareas_subred
  associate_public_ip_address          = true
  vpc_security_group_ids               = [aws_security_group.tareas.id]
  iam_instance_profile                 = aws_iam_instance_profile.tareas.name
  instance_initiated_shutdown_behavior = "stop"

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 30
    encrypted   = true
    tags        = { Name = "inventaio-produccion-tareas" }
  }

  # El primer arranque instala lo necesario y la corrida; cada arranque después corre la tarea y apaga la máquina
  user_data = templatefile("${path.module}/tareas.sh.tftpl", {
    repositorio = "https://github.com/ddelgadillod/InventaIO.git"
    rama        = "develop"
    bucket      = local.tareas_bucket
    bucket_bd   = var.bucket_volcados
    tema        = module.ambiente.tema_avisos
  })

  tags = {
    Name     = "inventaio-produccion-tareas"
    Ambiente = "produccion-tareas"
  }

  # associate_public_ip_address: apagada, la máquina no tiene IP pública y el proveedor lee false, lo que obligaría a
  # reemplazarla en cada plan. La interfaz conserva la opción y AWS le da una IP pública nueva al encenderla
  lifecycle {
    ignore_changes = [ami, user_data, associate_public_ip_address]
  }
}

# ── El horario: los lunes a las 6:00 de Bogotá, como el reentrenamiento local de INV-62 ────
resource "aws_iam_role" "tareas_horario" {
  name        = "inventaio-produccion-tareas-horario"
  description = "InventAI/o produccion: EventBridge Scheduler enciende la maquina de tareas"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.cuenta.account_id } }
    }]
  })
}

resource "aws_iam_role_policy" "tareas_horario" {
  name = "encender"
  role = aws_iam_role.tareas_horario.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "ec2:StartInstances"
      Resource = aws_instance.tareas.arn
    }]
  })
}

resource "aws_scheduler_schedule" "tareas" {
  name                         = "inventaio-produccion-tareas"
  description                  = "InventAI/o produccion: enciende la maquina de tareas; se apaga sola al terminar"
  schedule_expression          = var.horario_tareas
  schedule_expression_timezone = "America/Bogota"
  state                        = var.tareas_activas ? "ENABLED" : "DISABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = "arn:aws:scheduler:::aws-sdk:ec2:startInstances"
    role_arn = aws_iam_role.tareas_horario.arn
    input    = jsonencode({ InstanceIds = [aws_instance.tareas.id] })
  }
}

# ── La alarma de deriva (tarea 14) ──────────────────
# La corrida publica el PSI máximo de las variables vigiladas (scripts/tareas/deriva.py). Por encima de 0,25 se considera
# una deriva fuerte. Los datos llegan una vez por semana: los días sin dato no cuentan como falla
resource "aws_cloudwatch_metric_alarm" "deriva" {
  alarm_name          = "inventaio-produccion-deriva"
  alarm_description   = "InventAI/o produccion: deriva fuerte de los datos o del objetivo (PSI maximo por encima de 0,25)"
  namespace           = "InventAIo/Tareas"
  metric_name         = "DerivaPSIMaxima"
  statistic           = "Maximum"
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0.25
  period              = 86400
  evaluation_periods  = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = [module.ambiente.tema_avisos]
  ok_actions          = [module.ambiente.tema_avisos]
}

# ── La alarma de la calibración (INV-73) ────────────
# La corrida publica cuántas ramas y estratos (con 200 filas o más) están a más de 0,05 del objetivo de negocio
# (ml_service/prediccion/calibracion.py). Se calcula una vez por mes de datos y cada semana se publica el último
# resultado. Los días sin dato mantienen el estado: avisa al salirse y otra vez al volver, no cada semana
resource "aws_cloudwatch_metric_alarm" "calibracion" {
  alarm_name          = "inventaio-produccion-calibracion"
  alarm_description   = "InventAI/o produccion: el pronostico se salio de la calibracion (una rama o un estrato a mas de 0,05 del objetivo). La accion registrada esta en calibracion.json de la corrida: reestimar el ajuste o las razones, sin tocar el modelo"
  namespace           = "InventAIo/Tareas"
  metric_name         = "CalibracionGruposFuera"
  statistic           = "Maximum"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  period              = 86400
  evaluation_periods  = 1
  treat_missing_data  = "ignore"
  alarm_actions       = [module.ambiente.tema_avisos]
  ok_actions          = [module.ambiente.tema_avisos]
}

# ── Los lotes de predicciones (INV-73) ──────────────
# La máquina de producción sube cada lunes el lote de lo que sirve el pronóstico (scripts/guardar_predicciones.sh) a
# predicciones/ del bucket de la bodega. Va aparte del rol del módulo para no tocar el de staging, que no guarda lotes
resource "aws_iam_role_policy" "predicciones" {
  name = "inventaio-produccion-predicciones"
  role = module.ambiente.rol_maquina
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "GuardarPredicciones"
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "arn:aws:s3:::${var.bucket_volcados}/predicciones/*"
      },
    ]
  })
}
