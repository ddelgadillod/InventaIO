"""
Vera y la búsqueda de la guía en un ambiente desplegado (INV-72, definición de hecho 6: verificada en producción).

    cd nlp_agent
    python -m evaluacion.guia_desplegada https://<ambiente> --claves ~/.config/inventaio/claves-staging.json \\
        --salida ../evidencias/INV-69/produccion

Hace las preguntas de un conjunto congelado de la guía (por defecto `guia-rag-dev-3`, el de la decisión de la tercera
ronda) una vez, por /api/chat/message, con la cuenta del gerente. Cuenta en cuántas Vera cita la sección esperada y,
en las que no tienen respuesta en la guía, en cuántas dice que no tiene la información.

Sirve para saber si el ambiente usa el reordenamiento o cayó a la búsqueda anterior, por ejemplo si falta el permiso
de Titan:

| Medición | Búsqueda anterior (local, 3 corridas) | Reordenamiento (local, 3 corridas) | Staging (3-dic, 1 corrida) |
| --- | --- | --- | --- |
| Cita la sección esperada | 57 % | 78 % | 73 % |
| Se abstiene sin respuesta | 90 % | 97 % | 100 % |

Pasa con la cita en al menos el 65 % y la abstención en al menos el 90 %. Con una sola corrida de 30 preguntas el
margen es amplio: si falla por poco, conviene repetirla. Solo usa la biblioteca estándar; las respuestas completas
van a --salida, que debe ser una carpeta privada (evidencias/), y la clave nunca se imprime.
"""
import argparse
import json
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from agente.fidelidad import _sin_informacion

CONJUNTOS = Path(__file__).resolve().parent / "conjuntos"
# A veces Vera escribe la fuente en negrita («**Fuente:** Guía de uso, sección 12.11 …»; staging, 4-dic): también cuenta
CITA = re.compile(r"Fuente:(?:\*\*)? Guía de uso, sección (\d+\.\d+)")
MINIMO_CITA = 0.65
MINIMO_ABSTENCION = 0.90
ESPERA_S = 150


def pedir(base: str, metodo: str, ruta: str, cuerpo=None, token=None, timeout=60):
    cabeceras = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    return urllib.request.urlopen(urllib.request.Request(base + ruta, data=datos, headers=cabeceras, method=metodo),
                                  timeout=timeout)


def entrar(base: str, correo: str, clave: str) -> str:
    with pedir(base, "POST", "/api/auth/login", {"email": correo, "password": clave}) as r:
        return json.loads(r.read())["access_token"]


def preguntar(base: str, token: str, pregunta: str) -> dict:
    """El texto de la respuesta de Vera y el evento final (done o error) del flujo SSE."""
    inicio, texto, nombre, fin = time.monotonic(), "", None, {}
    with pedir(base, "POST", "/api/chat/message", {"mensajes": [{"rol": "usuario", "texto": pregunta}]}, token,
               ESPERA_S) as r:
        for linea in r:
            linea = linea.decode("utf-8").rstrip("\n")
            if linea.startswith("event: "):
                nombre = linea[7:]
            elif linea.startswith("data: "):
                datos = json.loads(linea[6:])
                if nombre == "token":
                    texto += datos.get("texto", "")
                elif nombre in ("done", "error"):
                    fin = {"evento": nombre, **datos}
    return {"texto": texto, "fin": fin, "s": round(time.monotonic() - inicio, 2)}


def calificar(pregunta: dict, respuesta: dict) -> dict:
    """Si cita una de las secciones esperadas (con respuesta) o si se abstiene (sin respuesta)."""
    m = CITA.search(respuesta["texto"])
    fila = {"id": pregunta["id"], "evento": respuesta["fin"].get("evento"), "s": respuesta["s"],
            "seccion_citada": m.group(1) if m else None}
    if pregunta.get("seccion_esperada"):
        fila["cita"] = bool(m) and m.group(1) in pregunta["seccion_esperada"]
    else:
        fila["abstiene"] = _sin_informacion(respuesta["texto"])
    return fila


def resumen(filas: list[dict]) -> dict:
    con = [f for f in filas if "cita" in f]
    sin = [f for f in filas if "abstiene" in f]
    tiempos = sorted(f["s"] for f in filas if f["evento"] == "done")
    r = {
        "preguntas": len(filas),
        "errores": sum(f["evento"] != "done" for f in filas),
        "cita": sum(f["cita"] for f in con) / len(con) if con else None,
        "cita_n": len(con),
        "abstencion": sum(f["abstiene"] for f in sin) / len(sin) if sin else None,
        "abstencion_n": len(sin),
        "p95_s": tiempos[min(len(tiempos) - 1, int(0.95 * len(tiempos)))] if tiempos else None,
    }
    r["pasa"] = (r["errores"] == 0 and (r["cita"] or 0) >= MINIMO_CITA
                 and (r["abstencion"] is None or r["abstencion"] >= MINIMO_ABSTENCION))
    return r


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("base", help="https://<ambiente>")
    a.add_argument("--claves", type=Path, required=True, help="JSON {correo: clave}")
    a.add_argument("--usuario", default="gerente@inventaio.co")
    a.add_argument("--conjunto", default="guia-rag-dev-3")
    a.add_argument("--salida", type=Path, required=True, help="carpeta privada para las respuestas")
    args = a.parse_args(argv)
    base = args.base.rstrip("/")
    claves = json.loads(args.claves.expanduser().read_text(encoding="utf-8"))
    preguntas = json.loads((CONJUNTOS / args.conjunto / "preguntas.json").read_text(encoding="utf-8"))["preguntas"]
    token = entrar(base, args.usuario, claves[args.usuario])
    filas, respuestas = [], []
    for p in preguntas:
        try:
            r = preguntar(base, token, p["pregunta"])
        except OSError as e:
            r = {"texto": "", "fin": {"evento": "error", "codigo": type(e).__name__}, "s": 0.0}
        fila = calificar(p, r)
        filas.append(fila)
        respuestas.append({**fila, "pregunta": p["pregunta"], "texto": r["texto"]})
        marca = ("cita" if fila.get("cita") else "NO") if "cita" in fila else ("se abstiene" if fila["abstiene"] else "RESPONDE")
        print(f"  {p['id']:<7} {marca:<11} {fila['s']:5.1f} s")
    r = resumen(filas)
    args.salida.mkdir(parents=True, exist_ok=True)
    archivo = args.salida / f"guia-desplegada-{datetime.now():%Y-%m-%d_%H%M}.jsonl"
    archivo.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in [{"meta": True, "base": base,
                       "conjunto": args.conjunto, **r}, *respuestas]), encoding="utf-8")
    print(f"Cita la sección esperada: {r['cita']:.0%} de {r['cita_n']} (mínimo {MINIMO_CITA:.0%}); se abstiene: "
          f"{(r['abstencion'] or 0):.0%} de {r['abstencion_n']} (mínimo {MINIMO_ABSTENCION:.0%}); errores: "
          f"{r['errores']}; p95 {r['p95_s']} s → {'PASA' if r['pasa'] else 'NO PASA'}")
    print(f"Respuestas: {archivo}")
    return 0 if r["pasa"] else 1


if __name__ == "__main__":
    sys.exit(main())
