#!/usr/bin/env python3
"""
InventAI/o — Verificación de un ambiente desplegado, pensada para producción (INV-69). Con ella se cierran también
la última casilla de INV-70 (la PWA en producción) y la de INV-72 (Vera verificada en producción).

Corre tres pasos en orden y deja el resumen y las salidas en --salida:

  1. humo        scripts/humo_staging.py: HTTPS, la aplicación, la salud con la versión y el commit esperados, el
                 login, los datos, las alertas con IA, las compras, el chat y el 404
  2. guia        nlp_agent/evaluacion/guia_desplegada.py: Vera cita la guía y se abstiene como con el reordenamiento
  3. pwa         scripts/pwa_sin_conexion.py: la aplicación instalable y el modo sin conexión, con capturas

    python3 scripts/verificar_produccion.py https://<ambiente> --claves ~/.config/inventaio/claves-produccion.json \\
        --version 4.0.0 --commit abc1234 --salida evidencias/INV-69/produccion \\
        --python-navegador <python con playwright>

--claves es un JSON {correo: clave} con el gerente y la administradora de PRINCIPAL; las claves nunca se imprimen
ni quedan en --salida (el paso de humo las recibe en un archivo temporal que se borra al terminar). --salida debe ser
una carpeta privada (evidencias/), porque las capturas y las respuestas muestran cifras del negocio. Sale con 1 si
algún paso falla. Con --omitir se salta un paso, por ejemplo la PWA si no hay Playwright a mano.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
PASOS = ("humo", "guia", "pwa")
GERENTE = "gerente@inventaio.co"


def correr(nombre: str, comando: list[str], salida: Path, cwd: Path = RAIZ, entorno: dict | None = None) -> tuple[bool, float]:
    print(f"\n== {nombre}: {' '.join(Path(c).name if c.startswith('/') else c for c in comando[:3])} …", flush=True)
    inicio = time.monotonic()
    with open(salida / f"{nombre}.log", "w", encoding="utf-8") as registro:
        proceso = subprocess.Popen(comando, cwd=cwd, env={**os.environ, **(entorno or {})},
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for linea in proceso.stdout:
            print(linea, end="", flush=True)
            registro.write(linea)
        codigo = proceso.wait()
    return codigo == 0, time.monotonic() - inicio


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("base", help="https://<ambiente>")
    a.add_argument("--claves", type=Path, required=True, help="JSON {correo: clave}")
    a.add_argument("--version", help="la versión que debe responder /api/health")
    a.add_argument("--commit", help="el commit que debe responder /api/health")
    a.add_argument("--salida", type=Path, default=RAIZ / "evidencias" / "INV-69" / "produccion")
    a.add_argument("--python-agente", default=sys.executable, help="el Python para el paso de Vera (solo biblioteca estándar)")
    a.add_argument("--python-navegador", default=sys.executable, help="un Python con playwright, para el paso de la PWA")
    a.add_argument("--omitir", action="append", default=[], choices=PASOS)
    args = a.parse_args()
    base = args.base.rstrip("/")
    claves_ruta = args.claves.expanduser()
    claves = json.loads(claves_ruta.read_text(encoding="utf-8"))
    salida = (args.salida / datetime.now().strftime("%Y-%m-%d_%H%M")).resolve()
    salida.mkdir(parents=True, exist_ok=True)
    resultados = {}

    if "humo" not in args.omitir:
        with tempfile.TemporaryDirectory() as privado:
            credenciales = Path(privado) / "humo.env"
            credenciales.touch(mode=0o600)
            credenciales.write_text(f"HUMO_EMAIL={GERENTE}\nHUMO_CLAVE={claves[GERENTE]}\n", encoding="utf-8")
            comando = [sys.executable, str(RAIZ / "scripts" / "humo_staging.py"), base, "--credenciales", str(credenciales)]
            comando += [x for opcion, valor in (("--version", args.version), ("--commit", args.commit)) if valor
                        for x in (opcion, valor)]
            resultados["humo"] = correr("humo", comando, salida)
    if "guia" not in args.omitir:
        resultados["guia"] = correr("guia", [args.python_agente, "-m", "evaluacion.guia_desplegada", base,
                                             "--claves", str(claves_ruta), "--salida", str(salida)], salida,
                                    cwd=RAIZ / "nlp_agent")
    if "pwa" not in args.omitir:
        resultados["pwa"] = correr("pwa", [args.python_navegador, str(RAIZ / "scripts" / "pwa_sin_conexion.py"), base,
                                           str(salida / "capturas"), "--claves", str(claves_ruta)], salida)

    filas = [f"| {n} | {'pasa' if ok else 'NO PASA'} | {s:.0f} s | {n}.log |" for n, (ok, s) in resultados.items()]
    resumen = "\n".join([f"# Verificación de {base}", "", f"Fecha: {datetime.now():%Y-%m-%d %H:%M}. Versión esperada: "
                         f"{args.version or '—'}; commit esperado: {args.commit or '—'}.", "",
                         "| Paso | Resultado | Tiempo | Salida |", "| --- | --- | --- | --- |", *filas, ""])
    (salida / "resumen.md").write_text(resumen, encoding="utf-8")
    print("\n" + resumen + f"\nTodo en {salida}")
    return 0 if resultados and all(ok for ok, _ in resultados.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
