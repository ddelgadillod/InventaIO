# InventAI/o — El frontend compilado y servido por Nginx (ver frontend/README.md).
# En desarrollo se sigue usando `npm run dev`; esta imagen es la de producción.

# Debian y no Alpine: Vite 8 (Rolldown) y Tailwind 4 traen binarios nativos y el
# package-lock.json se generó en Linux con glibc
FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
# Con la red lenta, como el pip del Core API: más reintentos y esperas largas.
# La caché de BuildKit guarda lo ya descargado para el siguiente build
RUN --mount=type=cache,target=/root/.npm \
    npm ci --no-audit --no-fund --fetch-retries=6 --fetch-retry-mintimeout=20000 \
      --fetch-retry-maxtimeout=120000 --fetch-timeout=600000
COPY . .
# INV-68 (U2): el commit que muestra la interfaz junto a la versión; lo pasa el build de la imagen (INV-34).
# Vacío, solo se ve la versión de package.json
ARG VITE_COMMIT=
RUN npm run build

# Nginx sin root (INV-24, D8): la variante oficial "unprivileged" corre como el
# usuario nginx (101) y escucha en 8080, porque sin root no puede abrir el 80.
# En producción no publica puertos: Caddy, delante, pone el TLS (INV-34)
# Mainline (1.31) de forma temporal, desde el 1-dic-2026: la estable 1.30 se quedó en 1.30.6, con cuatro fallas
# corregidas en 1.30.7, que no salió. Se vuelve a la estable cuando haya 1.30.7 o 1.32 (ver .trivyignore)
FROM nginxinc/nginx-unprivileged:1.31-alpine
# La base del 19-oct trae brotli-libs 1.2.0-r1, con CVE-2026-111497 (CRITICAL,
# corregida en 1.2.1-r0): se actualiza aquí hasta que la base la incluya
USER root
RUN apk upgrade --no-cache brotli-libs
USER 101
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY nginx/chat-sse.conf /etc/nginx/snippets/chat-sse.conf
COPY nginx/cabeceras-seguridad.conf /etc/nginx/snippets/cabeceras-seguridad.conf
COPY nginx/upstream.conf /etc/nginx/snippets/upstream.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/ || exit 1
