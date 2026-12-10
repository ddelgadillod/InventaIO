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
