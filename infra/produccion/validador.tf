# ── Validador de la entrada (INV-69, la Lambda del plan de MLOps) ────
# Cada archivo que llega a entrada/ del bucket de las tareas dispara scripts/tareas/validar_entrada.py en Lambda.
# Cuando ya están los cuatro (ventas.csv, sucursales.csv, inventario.xlsx y entrada.json), los revisa con lo que
# espera el ETL y calcula la misma huella que la corrida. Deja el resultado en validacion/ del bucket y lo avisa por
# correo. Así un archivo mal formado se ve el día que se sube, y no el lunes en la corrida.
#
# Va fuera de la VPC (sin NAT): solo habla con S3, SNS y CloudWatch Logs. Solo usa la biblioteca estándar y el boto3
# del entorno de Lambda. Cuesta centavos: unos 30 s por entrada, dentro de la capa gratuita.

locals {
  validador = "inventaio-produccion-validador"
}

# El zip se arma en el plan desde el script del repositorio; su suma cambia la función solo si cambia el código
data "archive_file" "validador" {
  type        = "zip"
  source_file = "${path.module}/../../scripts/tareas/validar_entrada.py"
  output_path = "${path.module}/.build/validar_entrada.zip"
}

resource "aws_cloudwatch_log_group" "validador" {
  name              = "/aws/lambda/${local.validador}"
  retention_in_days = 30
}

resource "aws_iam_role" "validador" {
  name = local.validador
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "validador" {
  name = "validar-entrada"
  role = aws_iam_role.validador.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "Registros"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.validador.arn}:*"
      },
      {
        Sid      = "LeerLaEntrada"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.tareas.arn}/entrada/*"
      },
      {
        Sid       = "ListarLaEntrada"
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.tareas.arn
        Condition = { StringLike = { "s3:prefix" = ["entrada/*"] } }
      },
      {
        Sid      = "DejarElResultado"
        Effect   = "Allow"
        Action   = "s3:PutObject"
        Resource = "${aws_s3_bucket.tareas.arn}/validacion/*"
      },
      {
        Sid      = "Avisar"
        Effect   = "Allow"
        Action   = "sns:Publish"
        Resource = module.ambiente.tema_avisos
      },
    ]
  })
}

resource "aws_lambda_function" "validador" {
  function_name    = local.validador
  description      = "InventAI/o: valida la entrada de la maquina de tareas (scripts/tareas/validar_entrada.py)"
  role             = aws_iam_role.validador.arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "validar_entrada.manejador"
  filename         = data.archive_file.validador.output_path
  source_code_hash = data.archive_file.validador.output_base64sha256
  # Con 1 GB tiene más CPU: las ventas (cientos de MB) se leen por partes y se validan en menos de un minuto
  memory_size = 1024
  timeout     = 300

  environment {
    variables = { TEMA = module.ambiente.tema_avisos }
  }

  depends_on = [aws_cloudwatch_log_group.validador, aws_iam_role_policy.validador]
}

resource "aws_lambda_permission" "validador_s3" {
  statement_id   = "DesdeElBucketDeTareas"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.validador.function_name
  principal      = "s3.amazonaws.com"
  source_arn     = aws_s3_bucket.tareas.arn
  source_account = data.aws_caller_identity.cuenta.account_id
}

# Solo entrada/: el resultado va a validacion/, así que no se dispara a sí misma
resource "aws_s3_bucket_notification" "tareas" {
  bucket = aws_s3_bucket.tareas.id

  lambda_function {
    lambda_function_arn = aws_lambda_function.validador.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "entrada/"
  }

  depends_on = [aws_lambda_permission.validador_s3]
}
