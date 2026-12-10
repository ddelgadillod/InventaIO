#!/usr/bin/env bash
# InventAI/o — Publica la web de un tag en S3 y CloudFront (la usa .github/workflows/desplegar.yml, con el rol del
# entorno de GitHub). Saca los archivos de la imagen inventaio-web del tag, así que la web es la misma que se probó:
#   bash scripts/publicar_web.sh <ambiente> <tag>              # después de un despliegue exitoso
#   bash scripts/publicar_web.sh <ambiente> <tag> --si-falta   # antes del despliegue, solo si el bucket no tiene la web
#
# --si-falta es para el primer despliegue de un ambiente (o un bucket de la web recién creado): la prueba de humo pide
# «/» y la web todavía no está en S3, así que el despliegue fallaba y volvía atrás (INV-69, v4.0.0-rc.1). Cuando el
# bucket ya tiene index.html no hace nada, y la web se publica después de un despliegue exitoso, como siempre.
#
# El bucket, la distribución y la URL salen de Parameter Store (/inventaio/<ambiente>/…) y van ocultos en el registro.
# Si el ambiente todavía no tiene su infraestructura (infra/), no hace nada.
set -euo pipefail

[[ $# -ge 2 ]] || { echo "uso: publicar_web.sh <ambiente> <tag> [--si-falta]" >&2; exit 2; }
AMBIENTE=$1
TAG=$2
MODO=${3:-}

parametro() { aws ssm get-parameter --name "/inventaio/$AMBIENTE/$1" --query Parameter.Value --output text 2>/dev/null; }
resumen() { if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then echo "$*" >> "$GITHUB_STEP_SUMMARY"; fi; }

if ! bucket=$(parametro bucket-web); then
    echo "::notice::$AMBIENTE todavía no tiene la web en S3 (infra/): no se publicó"
    exit 0
fi
distribucion=$(parametro distribucion-web)
url=$(parametro url-publica)
echo "::add-mask::$bucket"
echo "::add-mask::$distribucion"

if [[ $MODO == --si-falta ]]; then
    if aws s3api head-object --bucket "$bucket" --key index.html >/dev/null 2>&1; then
        echo "La web ya está en S3: la de $TAG se publica después del despliegue"
        exit 0
    fi
    echo "::notice::La web de $AMBIENTE no está en S3 (primer despliegue): se publica antes, para que la prueba de humo la encuentre"
fi

dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
contenedor=$(docker create "ghcr.io/ddelgadillod/inventaio-web:$TAG")
docker cp "$contenedor:/usr/share/nginx/html" "$dir/web"
docker rm "$contenedor" >/dev/null

# Lo de assets/ lleva su hash en el nombre: se guarda un año. El resto (index.html, el ícono) se revisa en cada
# visita. Sin --delete: quien tenga abierta la versión anterior sigue encontrando sus archivos
aws s3 sync "$dir/web/assets" "s3://$bucket/assets" --only-show-errors --cache-control "public, max-age=31536000, immutable"
aws s3 sync "$dir/web" "s3://$bucket" --only-show-errors --exclude "assets/*" --cache-control "no-cache"
# INV-70: el manifiesto con su tipo (el de la extensión .webmanifest no siempre se adivina); sw.js va como cualquier
# archivo fuera de assets/, sin caché larga, para que la versión nueva llegue en la próxima visita
if [[ -f $dir/web/manifest.webmanifest ]]; then
    aws s3 cp "$dir/web/manifest.webmanifest" "s3://$bucket/manifest.webmanifest" --only-show-errors \
        --content-type "application/manifest+json" --cache-control "no-cache"
fi
invalidacion=$(aws cloudfront create-invalidation --distribution-id "$distribucion" --paths "/*" \
    --query Invalidation.Id --output text)
aws cloudfront wait invalidation-completed --distribution-id "$distribucion" --id "$invalidacion"
# CloudFront sirve justo el index.html que se acaba de subir (el que apunta a los archivos de este tag)
if ! curl -fsS --max-time 20 "$url/index.html" | cmp -s - "$dir/web/index.html"; then
    echo "::error::CloudFront no sirve el index.html de $TAG"
    exit 1
fi
resumen "### Web de \`$TAG\` publicada en CloudFront"
