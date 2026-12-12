#!/usr/bin/env python3
"""
InventAI/o — La aplicación instalable de punta a punta en un navegador real (INV-70, docs/INV-70-requerimientos.md).

Recorre, con Playwright y Chromium: el manifiesto y los íconos; el service worker; lo que se guarda (solo la lista
blanca, con el usuario en la clave); el Dashboard y las Alertas sin conexión, con el banner, el menú y Vera; que otra
persona en el mismo equipo no vea lo de la anterior, y que cerrar sesión borre lo guardado.

    pip install playwright        # aparte: no es una dependencia del proyecto
    python scripts/pwa_sin_conexion.py http://127.0.0.1:4173 evidencias/INV-70/local
    python scripts/pwa_sin_conexion.py https://<staging> evidencias/INV-70/staging --claves ~/.config/inventaio/claves-staging.json

Las claves salen de INVENTAIO_CLAVE_PRUEBA (todas iguales, como en la pila local) o de un JSON {correo: clave}; nunca
se imprimen. CHROME apunta a un Chromium ya descargado si no se quiere bajar el de esta versión de Playwright. Las
capturas muestran cifras del negocio: van a la carpeta privada de evidencias. Sale con 1 si alguna comprobación falla.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

argumentos = argparse.ArgumentParser()
argumentos.add_argument("base")
argumentos.add_argument("capturas", type=Path)
argumentos.add_argument("--claves", type=Path, help="JSON {correo: clave}; sin él, INVENTAIO_CLAVE_PRUEBA")
args = argumentos.parse_args()
BASE, CAPTURAS = args.base.rstrip("/"), args.capturas
CAPTURAS.mkdir(parents=True, exist_ok=True)
CLAVES = json.loads(args.claves.expanduser().read_text()) if args.claves else None
CHROME = os.environ.get("CHROME")
resultados = []




def cerrar_sesion(page):
    """INV-39: «Cerrar sesión» va en el menú de usuario del encabezado (las iniciales); hasta la v4.0.0, en el pie del
    menú lateral."""
    boton = page.get_by_role("button", name="Cerrar sesión")
    if not boton.is_visible():
        page.get_by_role("button", name=re.compile(r"^Cuenta de ")).click()
    boton.click()

def boton_alertas(page):
    """INV-39: Alertas es la campana del encabezado («Alertas: N activas»); hasta la v4.0.0, un botón del menú lateral.
    El nombre que empieza con «Alertas» encuentra las dos."""
    return page.get_by_role("button", name=re.compile(r"^Alertas")).first

def ok(nombre, condicion, detalle=""):
    resultados.append((nombre, bool(condicion), detalle))
    print(("OK   " if condicion else "FALLA") + f" {nombre}" + (f" · {detalle}" if detalle else ""))


def entrar(page, correo):
    page.goto(f"{BASE}/login")
    page.fill("#login-email", correo)
    page.fill("#login-password", CLAVES[correo] if CLAVES else os.environ["INVENTAIO_CLAVE_PRUEBA"])
    page.get_by_role("button", name="Iniciar sesión").click()
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible(timeout=30000)


def claves_guardadas(page):
    return page.evaluate("""async () => {
        const c = await caches.open('inventaio-datos-v1'); return (await c.keys()).map(r => r.url) }""")


with sync_playwright() as p:
    navegador = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
    contexto = navegador.new_context(viewport={"width": 1280, "height": 800}, service_workers="allow")
    page = contexto.new_page()
    errores_csp = []
    page.on("console", lambda m: errores_csp.append(m.text) if "Content Security Policy" in m.text else None)

    # 1. Manifiesto e íconos
    page.goto(f"{BASE}/login")
    manifiesto = page.evaluate("async () => (await fetch(document.querySelector('link[rel=manifest]').href)).json()")
    ok("el manifiesto se enlaza y trae nombre, standalone, colores e íconos",
       manifiesto.get("display") == "standalone" and manifiesto.get("theme_color") == "#1e3a5f"
       and {i["purpose"] for i in manifiesto["icons"]} == {"any", "maskable"}, json.dumps(manifiesto["icons"][-1]))
    ok("favicon e ícono de iPhone enlazados",
       page.locator('link[rel=icon]').count() == 2 and page.locator('link[rel=apple-touch-icon]').count() == 1)

    # 2. Gerente con conexión: el service worker se instala y, tras recargar, controla la página
    entrar(page, "gerente@inventaio.co")
    page.evaluate("async () => { await navigator.serviceWorker.ready }")
    page.reload()
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible(timeout=30000)
    ok("el service worker controla la página", page.evaluate("() => !!navigator.serviceWorker.controller"))
    # Lo mismo que el panel Application: Chrome dice si encuentra algo que impida instalarla
    # La sesión de depuración se cierra enseguida: abierta, el modo sin conexión de Playwright no se aplica
    cdp = contexto.new_cdp_session(page)
    errores = cdp.send("Page.getInstallabilityErrors").get("installabilityErrors", [])
    cdp.detach()
    ok("Chrome no reporta errores de instalación", not errores, "; ".join(e.get("errorId", "") for e in errores))
    page.wait_for_load_state("networkidle")
    boton_alertas(page).click()
    expect(page.get_by_role("heading", name="Alertas", exact=True)).to_be_visible()
    # Con la lista en pantalla, el service worker la guarda justo después de responder: se espera a que quede escrita
    expect(page.get_by_text(re.compile(r"\d alertas? activas?")).first).to_be_visible(timeout=60000)
    for _ in range(30):
        if any(c.split("/api/")[1].startswith("alertas?") for c in claves_guardadas(page)):
            break
        page.wait_for_timeout(500)
    claves = claves_guardadas(page)
    rutas = sorted({c.split("/api/")[1].split("?")[0] for c in claves})
    ok("guarda solo la lista blanca, con el usuario en la clave",
       claves and all("__usuario=" in c for c in claves) and not any("alertas/ml" in c or "chat" in c for c in claves),
       ", ".join(rutas))
    usuario_gerente = {c.split("__usuario=")[1] for c in claves}

    # 3. Sin conexión: recarga, banner, Dashboard y Alertas guardados, menú y Vera
    contexto.set_offline(True)
    page.goto(f"{BASE}/dashboard")
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible(timeout=30000)
    ok("sin conexión abre el Dashboard con la sesión guardada", True)
    banner = page.get_by_text("Sin conexión", exact=True)
    expect(banner).to_be_visible()
    ok("banner «Sin conexión» con la fecha de lo guardado", "guardados el" in page.locator("[role=status]").first.inner_text(),
       page.locator("[role=status]").first.inner_text())
    ok("los datos del Dashboard se ven", page.get_by_text("Ventas del día").count() > 0)
    ok("Inventario desactivado con «Requiere conexión»",
       page.get_by_role("navigation").get_by_role("button", name="Inventario Requiere conexión").is_disabled())
    ok("Alertas sigue activo", boton_alertas(page).is_enabled())
    ok("Vera deshabilitada", page.get_by_role("button", name="Vera necesita conexión").is_disabled())
    page.screenshot(path=str(CAPTURAS / "01-dashboard-sin-conexion.png"), full_page=False)

    boton_alertas(page).click()
    expect(page.get_by_role("heading", name="Alertas", exact=True)).to_be_visible()
    page.wait_for_timeout(800)
    ok("las Alertas por reglas guardadas se ven", page.get_by_text("alertas activas").count() > 0)
    page.screenshot(path=str(CAPTURAS / "02-alertas-sin-conexion.png"))
    page.get_by_role("tab", name="Con IA").click()
    ok("«Con IA» avisa que necesita conexión", page.get_by_text("La pestaña «Con IA» necesita conexión").is_visible())
    page.goto(f"{BASE}/inventario")
    expect(page.get_by_role("heading", name="Inventario requiere conexión")).to_be_visible(timeout=15000)
    ok("Inventario por URL explica que requiere conexión", True)
    page.screenshot(path=str(CAPTURAS / "03-inventario-requiere-conexion.png"))

    # 4. Otra persona en el mismo equipo, sin cerrar la sesión del gerente (por ejemplo, la sesión venció)
    contexto.set_offline(False)
    page.goto(f"{BASE}/dashboard")
    page.evaluate("() => { localStorage.removeItem('access_token'); localStorage.removeItem('refresh_token') }")
    entrar(page, "admin.principal@inventaio.co")
    page.wait_for_load_state("networkidle")
    contexto.set_offline(True)
    page.reload()
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible(timeout=30000)
    barra = page.get_by_role("banner").inner_text()
    ok("sin conexión, la administradora ve su perfil y su sucursal, no lo del gerente", "PRINCIPAL" in barra, barra.replace("\n", " · "))
    claves = claves_guardadas(page)
    ok("lo guardado de cada persona va con su propia clave",
       len({c.split("__usuario=")[1] for c in claves} - usuario_gerente) == 1)

    # 5. Cerrar sesión con conexión borra todo lo guardado
    contexto.set_offline(False)
    page.goto(f"{BASE}/dashboard")
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible(timeout=30000)
    cerrar_sesion(page)
    page.wait_for_url("**/login")
    # Lo que estaba en curso al cerrar la sesión llega después: tampoco debe volver a crear lo guardado
    page.wait_for_timeout(3000)
    quedan = page.evaluate("""async () => (await caches.has('inventaio-datos-v1'))
        ? (await (await caches.open('inventaio-datos-v1')).keys()).length : 0""")
    ok("cerrar sesión borra lo guardado, también lo que estaba en curso", quedan == 0, f"{quedan} respuestas guardadas")

    ok("sin violaciones de la política de seguridad de contenido", not errores_csp, "; ".join(errores_csp[:2]))
    navegador.close()

fallas = [r for r in resultados if not r[1]]
print(f"\n{len(resultados) - len(fallas)} de {len(resultados)} comprobaciones")
sys.exit(1 if fallas else 0)
