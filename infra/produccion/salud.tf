# ── Chequeo de salud de la aplicación (P14, criterio 5 de INV-69) ────
# La máquina de producción pide /api/health por CloudFront cada minuto, como lo haría una persona, y publica en
# CloudWatch la métrica InventAIo/Salud · Disponible (scripts/salud_publica.sh, con su temporizador inventaio-salud).
# Si falla 3 minutos seguidos, o si la métrica deja de llegar porque la máquina se cayó, llega un correo al mismo
# tema de los avisos.
#
# Reemplaza el chequeo de Route 53 del primer diseño: sus métricas solo existen en N. Virginia, y la política de la
# organización de la cuenta niega crear recursos allí (SNS:CreateTopic, 10-dic-2026). Así todo queda en Ohio, sin
# una segunda confirmación de correo, y cuesta menos de US$1 al mes.

resource "aws_cloudwatch_metric_alarm" "salud" {
  alarm_name          = "inventaio-produccion-salud-api"
  alarm_description   = "InventAI/o produccion: /api/health no responde por CloudFront durante 3 minutos (scripts/salud_publica.sh)"
  namespace           = "InventAIo/Salud"
  metric_name         = "Disponible"
  dimensions          = { Ambiente = "produccion" }
  statistic           = "Minimum"
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  period              = 60
  evaluation_periods  = 3
  # Sin datos también es una falla: la máquina o su temporizador dejaron de reportar
  treat_missing_data = "breaching"
  alarm_actions      = [module.ambiente.tema_avisos]
  ok_actions         = [module.ambiente.tema_avisos]
}

# ── La alarma de salud en silencio fuera del horario (decisión del usuario del 11-dic) ────
# La máquina se apaga a las 21:00 y se enciende a las 13:00 de lunes a sábado (main.tf). Apagada, la métrica deja de
# llegar y la alarma pasa a ALARM: a las 21:00 se le quitan las acciones y a las 13:20 se le devuelven, cuando la
# aplicación ya responde. Así no llegan correos cada noche ni cada mañana. Si al encender algo falla, la alarma ya
# está en ALARM y no vuelve a avisar: el humo de cada despliegue y el chequeo de la mañana lo cubren (guía, sección 4)

resource "aws_iam_role" "salud_horario" {
  name        = "inventaio-produccion-salud-horario"
  description = "InventAI/o produccion: EventBridge Scheduler silencia la alarma de salud fuera del horario"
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

resource "aws_iam_role_policy" "salud_horario" {
  name = "silenciar-la-alarma-de-salud"
  role = aws_iam_role.salud_horario.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["cloudwatch:DisableAlarmActions", "cloudwatch:EnableAlarmActions"]
      Resource = aws_cloudwatch_metric_alarm.salud.arn
    }]
  })
}

resource "aws_scheduler_schedule" "salud" {
  for_each = {
    silenciar = { expresion = "cron(0 21 * * ? *)", accion = "disableAlarmActions" }
    activar   = { expresion = "cron(20 13 ? * MON-SAT *)", accion = "enableAlarmActions" }
  }

  name                         = "inventaio-produccion-salud-${each.key}"
  description                  = "InventAI/o produccion: ${each.key} la alarma de salud"
  schedule_expression          = each.value.expresion
  schedule_expression_timezone = "America/Bogota"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = "arn:aws:scheduler:::aws-sdk:cloudwatch:${each.value.accion}"
    role_arn = aws_iam_role.salud_horario.arn
    input    = jsonencode({ AlarmNames = [aws_cloudwatch_metric_alarm.salud.alarm_name] })
  }
}
