# InventAI/o — Producción en k3s con servicios serverless (fase 6 de docs/INFRA-k3s-serverless-requerimientos.md e
# INV-69). Es el mismo módulo de staging, siempre encendido y protegido contra el borrado, más lo que staging no tiene:
# la bodega en RDS (bd.tf) y el chequeo de salud de la aplicación (salud.tf). Se aplica desde AWS CloudShell con
# despliegue/aws/tofu.sh (infra/README.md, «Producción»); el CI solo corre fmt y validate.

terraform {
  required_version = ">= 1.13.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.72.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }

  # El mismo bucket del estado que staging, con otra clave. El nombre lleva el número de la cuenta: lo pasa tofu.sh
  backend "s3" {
    key          = "produccion/terraform.tfstate"
    region       = "us-east-2"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = "us-east-2"
  default_tags {
    tags = {
      Proyecto = "inventaio"
      Ambiente = "produccion"
    }
  }
}

# Las métricas de los chequeos de Route 53 solo existen en N. Virginia: su alarma y su tema de SNS van allí (salud.tf)
provider "aws" {
  alias  = "virginia"
  region = "us-east-1"
  default_tags {
    tags = {
      Proyecto = "inventaio"
      Ambiente = "produccion"
    }
  }
}

module "ambiente" {
  source = "../modulos/ambiente"

  ambiente          = "produccion"
  etiqueta_ambiente = "produccion"
  tipo_instancia    = var.tipo_instancia
  dominio_origen    = var.dominio_origen
  correo_avisos     = var.correo_avisos
  bucket_volcados   = var.bucket_volcados
  # Lo crea despliegue/aws/fase1_despliegue_automatico.sh con ENTORNO=produccion, antes del primer plan
  rol_github = "inventaio-gha-produccion"

  # Siempre encendida (P16 es solo para staging) y protegida contra el borrado desde la API
  horario          = null
  proteger_borrado = true
}
