# ── Chequeo de salud de la aplicación (P14, criterio 5 de INV-69) ────
# Route 53 pide /api/health por CloudFront cada 30 s desde varias regiones, como lo haría una persona. Si el Core API
# no responde (502 o 504 de Caddy o de CloudFront), en unos 3 minutos llega un correo. Solo HTTPS, sin buscar texto
# en la respuesta: cuesta menos y el código ya distingue la caída. Sus métricas viven en N. Virginia, así que la
# alarma y su tema de SNS van allí, con su propia confirmación de correo

resource "aws_route53_health_check" "api" {
  fqdn              = trimprefix(module.ambiente.url_publica, "https://")
  type              = "HTTPS"
  port              = 443
  resource_path     = "/api/health"
  request_interval  = 30
  failure_threshold = 3
  enable_sni        = true
  tags              = { Name = "inventaio-produccion-api" }
}

resource "aws_sns_topic" "salud" {
  provider = aws.virginia
  name     = "inventaio-produccion-salud"
}

resource "aws_sns_topic_subscription" "salud" {
  provider  = aws.virginia
  topic_arn = aws_sns_topic.salud.arn
  protocol  = "email"
  endpoint  = var.correo_avisos
}

resource "aws_cloudwatch_metric_alarm" "salud" {
  provider = aws.virginia

  alarm_name          = "inventaio-produccion-salud-api"
  alarm_description   = "InventAI/o produccion: /api/health no responde desde Route 53 durante 3 minutos"
  namespace           = "AWS/Route53"
  metric_name         = "HealthCheckStatus"
  statistic           = "Minimum"
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  period              = 60
  evaluation_periods  = 3
  # Sin datos también es una falla: el chequeo dejó de reportar
  treat_missing_data = "breaching"
  dimensions         = { HealthCheckId = aws_route53_health_check.api.id }
  alarm_actions      = [aws_sns_topic.salud.arn]
  ok_actions         = [aws_sns_topic.salud.arn]
}
