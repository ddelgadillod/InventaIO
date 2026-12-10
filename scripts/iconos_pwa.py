#!/usr/bin/env python3
"""
InventAI/o — Íconos de la aplicación instalable (INV-70).

Parte del logo de frontend/public/icon-512.png (el hexágono con el cubo, fondo transparente) y genera, en
frontend/public:

  icon-192.png, icon-512.png   para el manifiesto («any»): fondo azul marino y el logo al 76 %
  icon-maskable-512.png        para Android («maskable»): el logo al 62 %, dentro de la zona segura del 80 %
  apple-touch-icon.png         para iPhone (180 px): con fondo, porque iOS pinta de negro lo transparente
  favicon.ico                  16, 32 y 48 px, transparente, para los navegadores que lo piden sin enlace

Decisión del usuario del 3-dic: fondo azul marino #162d4a (docs/INV-70-requerimientos.md). Uso, desde la raíz:

    python scripts/iconos_pwa.py

El logo de origen se guarda como frontend/public/logo/logo-512.png la primera vez, para poder repetir el proceso
después de reemplazar icon-512.png por la versión con fondo.
"""
from pathlib import Path

from PIL import Image

PUBLICO = Path(__file__).resolve().parents[1] / "frontend" / "public"
ORIGEN = PUBLICO / "logo" / "logo-512.png"
FONDO = (22, 45, 74, 255)  # #162d4a


def logo() -> Image.Image:
    if not ORIGEN.exists():
        Image.open(PUBLICO / "icon-512.png").convert("RGBA").save(ORIGEN, optimize=True)
    imagen = Image.open(ORIGEN).convert("RGBA")
    return imagen.crop(imagen.getbbox())


def con_fondo(lado: int, escala: float) -> Image.Image:
    lienzo = Image.new("RGBA", (lado, lado), FONDO)
    figura = logo()
    figura.thumbnail((round(lado * escala), round(lado * escala)), Image.LANCZOS)
    lienzo.alpha_composite(figura, ((lado - figura.width) // 2, (lado - figura.height) // 2))
    return lienzo


def main() -> None:
    con_fondo(192, 0.76).convert("RGB").save(PUBLICO / "icon-192.png", optimize=True)
    con_fondo(512, 0.76).convert("RGB").save(PUBLICO / "icon-512.png", optimize=True)
    con_fondo(512, 0.62).convert("RGB").save(PUBLICO / "icon-maskable-512.png", optimize=True)
    con_fondo(180, 0.72).convert("RGB").save(PUBLICO / "apple-touch-icon.png", optimize=True)
    cuadrado = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    figura = logo()
    cuadrado.alpha_composite(figura, ((512 - figura.width) // 2, (512 - figura.height) // 2))
    cuadrado.save(PUBLICO / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    print("Íconos generados en", PUBLICO)


if __name__ == "__main__":
    main()
