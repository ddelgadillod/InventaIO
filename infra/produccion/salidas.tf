output "url_publica" {
  value = module.ambiente.url_publica
}

output "ip_elastica" {
  value = module.ambiente.ip_elastica
}

output "dominio_origen" {
  value = module.ambiente.dominio_origen
}

output "bucket_web" {
  value = module.ambiente.bucket_web
}

output "distribucion" {
  value = module.ambiente.distribucion
}

output "instancia" {
  value = module.ambiente.instancia
}

output "rds_identificador" {
  value = aws_db_instance.bodega.identifier
}
