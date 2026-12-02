"""
Las entidades respaldadas en las respuestas de Vera (INV-72, criterio 6; docs/VERA-ALUCINACION-Y-METRICAS.md, sección 6,
fase 3).

    cd nlp_agent
    python -m evaluacion.entidades ../evidencias/resultados-agente/<fecha>_<entorno>/*.jsonl [--detalle]

Por cada respuesta: los códigos y nombres de productos, las sucursales y las fechas que menciona, y cuáles no vienen de
una herramienta, de la pregunta ni de las instrucciones de Vera para ese rol (agente/fidelidad.py). La meta es el
100 % de entidades respaldadas, con su intervalo de Wilson.
"""
import argparse
import json
import sys
from pathlib import Path

from agente.fidelidad import entidades, entidades_no_respaldadas
from agente.prompt import prompt_sistema, quien
from evaluacion import rag_estadistica as est


def _conjunto(meta: dict) -> str:
    return (meta.get("conjunto") or "").split(" ")[0]


def medir(ruta: Path) -> dict:
    from evaluacion.conjunto import cargar
    lineas = [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]
    meta = lineas[0] if lineas and lineas[0].get("meta") else {}
    version = meta.get("version_prompt") or "v2"
    try:
        preguntas = {p.id: p for p in cargar("local", _conjunto(meta)).preguntas}
    except Exception:  # noqa: BLE001 — un conjunto que ya no existe: solo los resultados y el texto
        preguntas = {}
    total = malas = 0
    detalle = []
    for x in lineas[1 if meta else 0:]:
        p = preguntas.get(x.get("id"))
        rol = x.get("rol") or (p.rol if p else None)
        sucursal = p.sucursal_usuario if p else None
        contexto = ((p.pregunta if p else "") + "\n" + " ".join(t.texto for t in (p.turnos_previos if p else []))
                    + "\n" + prompt_sistema(quien(rol, sucursal), rol, sucursal, version))
        texto = x.get("texto") or ""
        n = len(entidades(texto))
        no = entidades_no_respaldadas(texto, contexto, x.get("resultados") or [])
        total += n
        malas += len(no)
        if no:
            detalle.append({"id": x.get("id"), "corrida": x.get("corrida"), "no_respaldadas": no})
    p, lo, hi = est.wilson(total - malas, total) if total else (float("nan"),) * 3
    return {"archivo": ruta.parent.name, "entidades": total, "no_respaldadas": malas, "respaldadas": p,
            "respaldadas_ic_inf": lo, "respaldadas_ic_sup": hi, "respuestas_con_fallas": len(detalle), "detalle": detalle}


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("archivos", nargs="+", type=Path)
    a.add_argument("--detalle", action="store_true", help="lista las entidades sin respaldo")
    args = a.parse_args(argv)
    for ruta in args.archivos:
        r = medir(ruta)
        print(f"{r['archivo']}: {r['entidades']} entidades, {r['no_respaldadas']} sin respaldo "
              f"({r['respaldadas']:.1%} respaldadas [{r['respaldadas_ic_inf']:.1%}, {r['respaldadas_ic_sup']:.1%}]) "
              f"en {r['respuestas_con_fallas']} respuestas")
        if args.detalle:
            for d in r["detalle"]:
                print(f"   {d['id']} c{d['corrida']}: {d['no_respaldadas']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
