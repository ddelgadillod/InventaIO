"""
La decisión: BM25 frente a la híbrida con la regla preregistrada (INV-72, criterio 5; docs/INV-72-rag-hibrido.md,
secciones 7 y 9.3).

    cd nlp_agent
    python -m evaluacion.rag_comparar --fecha 2026-12-03 \\
        --juez-bm25 ../evidencias/rag/<fecha>_juez_<entorno-bm25> --juez-hibrida ../evidencias/rag/<fecha>_juez_<entorno-hibrida> \\
        --kappa ../evidencias/rag/<fecha>_validacion_juez/kappa.json --mlflow

Lee las salidas de `evaluacion.rag_recuperacion medir` (carpetas «<fecha>_<sistema>_<conjunto>») y de
`evaluacion.rag_juez calificar`, aplica los puntos 1 a 5 de la regla y deja el 6 (la regresión de 61 × 3) pendiente
para después de integrar. El resultado va a evidencias/rag/<fecha>_decision/ y, con --mlflow, al experimento
`rag-comparacion`.
"""
import argparse
import csv
import datetime as dt
import json
import math
import os
import sys
from pathlib import Path

from evaluacion import rag_estadistica as est
from evaluacion.rag_recuperacion import SALIDA, _preregistro

EXPERIMENTO = "rag-comparacion"
DESCRIPCION = ("INV-72, criterio 5: la decisión de la búsqueda híbrida con la regla preregistrada "
               "(docs/INV-72-rag-hibrido.md, sección 7). Un run por decisión.")
ABSTENCION = ("guia-rag-dev", "abstencion-dev", "abstencion")       # las 36 sin respuesta (sección 6.2)
# La regla (sección 7), fijada antes de medir
MEJORA_MINIMA = 3                   # preguntas de hit@3 en guia-rag-dev (formulario del 1-dic)
ABSTENCION_MINIMA = 0.9
TOLERANCIA_PREGUNTAS = 1
TOLERANCIA_FIDELIDAD = 0.05
TOLERANCIA_CITA = 0.05
# Formulario del 1-dic: decide el p95 de lo que la búsqueda híbrida tardaría dentro de AWS (la latencia de Bedrock del
# embedding más el cómputo); el p95 local de punta a punta se reporta y no decide (la red local suma de 0,3 a 4 s)
TOLERANCIA_P95_MS = 1000.0
# Enmienda 2 (tercera ronda): con el reordenamiento decide el p95 de la búsqueda medido desde el equipo local
TOLERANCIA_P95_LOCAL_MS = 3000.0


def leer_recuperacion(raiz: Path, fecha: str, sistema: str, conjunto: str) -> list[dict]:
    ruta = raiz / f"{fecha}_{sistema}_{conjunto}" / f"{sistema}_{conjunto}_por_pregunta.csv"
    with ruta.open(encoding="utf-8") as fh:
        filas = list(csv.DictReader(fh))
    for f in filas:
        f["sin_respuesta"] = f["sin_respuesta"] == "True"
        f["pasa"] = f["pasa"] == "True"
        f["hit_3"] = int(f["hit_3"]) if f.get("hit_3") not in (None, "") else None
        f["ms_aws"] = float(f["ms_aws"]) if f.get("ms_aws") not in (None, "") else None
        f["ms"] = float(f["ms"]) if f.get("ms") not in (None, "") else None
    return filas


def leer_juez(carpeta: Path) -> list[dict]:
    return [json.loads(x) for x in (carpeta / "veredictos.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]


def _hits(filas: list[dict]) -> dict[str, int]:
    return {f["id"]: f["hit_3"] for f in filas if not f["sin_respuesta"]}


def _abstenciones(por_conjunto: dict[str, list[dict]], decision: str = "guia-rag-dev") -> tuple[int, int]:
    sin = [f for c in (decision, *ABSTENCION[1:]) for f in por_conjunto.get(c, []) if f["sin_respuesta"]]
    return sum(not f["pasa"] for f in sin), len(sin)


def _p95(filas: list[dict]) -> float | None:
    ms = sorted(f["ms_total"] for f in filas if f.get("ms_total") is not None)
    return ms[min(len(ms) - 1, int(math.ceil(0.95 * len(ms))) - 1)] if ms else None


def _diferencia(juez_b: list[dict], juez_h: list[dict], nombre: str) -> tuple[float, float, float] | None:
    from evaluacion.rag_juez import por_pregunta
    b, h = por_pregunta(juez_b, nombre), por_pregunta(juez_h, nombre)
    comunes = sorted(set(b) & set(h))
    return est.bootstrap_pareado([h[i] for i in comunes], [b[i] for i in comunes]) if comunes else None


def decidir(rec_b: dict[str, list[dict]], rec_h: dict[str, list[dict]], juez_b: list[dict], juez_h: list[dict],
            juez_valido: bool | None, decision: str = "guia-rag-dev", sistema: str = "hibrida") -> dict:
    """Los puntos 1 a 5 de la regla (sección 7). `rec_*` son las filas por pregunta de cada conjunto; `decision`, el
    conjunto de decisión (guia-rag-dev-2 en la segunda ronda). Sin las corridas del juez, el punto 5 queda sin medir."""
    r: dict = {"conjunto_decision": decision, "sistema": sistema}
    # 1. Principal: hit@3 en las 30 con respuesta del conjunto de decisión
    hb, hh = _hits(rec_b[decision]), _hits(rec_h[decision])
    ids = sorted(hb)
    solo_h = sum(hh[i] and not hb[i] for i in ids)
    solo_b = sum(hb[i] and not hh[i] for i in ids)
    r["hit_3_bm25"], r["hit_3_hibrida"] = sum(hb.values()), sum(hh.values())
    r["d_hit_3_preguntas"] = r["hit_3_hibrida"] - r["hit_3_bm25"]
    d, lo, hi = est.bootstrap_pareado([hh[i] for i in ids], [hb[i] for i in ids])
    r.update({"d_hit_3": d, "d_hit_3_ic_inf": lo, "d_hit_3_ic_sup": hi, "mcnemar_p": est.mcnemar_exacto(solo_h, solo_b),
              "solo_hibrida": solo_h, "solo_bm25": solo_b})
    r["regla_1"] = int(r["d_hit_3_preguntas"] >= MEJORA_MINIMA)
    # 2. Glosario en 60 de 60
    glo = _hits(rec_h["glosario"])
    r["glosario_hibrida"] = sum(glo.values())
    r["regla_2"] = int(r["glosario_hibrida"] == len(glo) == 60)
    # 3. Abstención de la búsqueda en las 36 sin respuesta
    ab, nb = _abstenciones(rec_b, decision)
    ah, nh = _abstenciones(rec_h, decision)
    r.update({"abstencion_busqueda_bm25": ab / nb if nb else float("nan"), "abstencion_busqueda_hibrida": ah / nh if nh else float("nan"),
              "abstencion_busqueda_n": nh})
    r["regla_3"] = int(nh > 0 and ah / nh >= ABSTENCION_MINIMA and ab - ah <= TOLERANCIA_PREGUNTAS)
    # 4. La aceptación de la guía no baja más de una pregunta
    gb, gh = sum(_hits(rec_b["guia"]).values()), sum(_hits(rec_h["guia"]).values())
    r.update({"guia_hit_3_bm25": gb, "guia_hit_3_hibrida": gh})
    r["regla_4"] = int(gb - gh <= TOLERANCIA_PREGUNTAS)
    # 5. Con Vera: abstención, fidelidad (si el juez es válido), cita y latencia
    from evaluacion.rag_juez import por_pregunta
    if not juez_b and not juez_h:
        r.update({"regla_5": None, "regla_5_partes": {}, "juez_valido": juez_valido, "regla_6": "pendiente"})
        if not r["regla_1"]:
            r["decision"], r["motivo"] = "no_adopta", (f"la híbrida suma {r['d_hit_3_preguntas']} preguntas de hit@3 y la "
                                                       f"regla pide {MEJORA_MINIMA}; Vera y el juez no se corrieron")
        elif all(r[f"regla_{k}"] for k in (2, 3, 4)):
            r["decision"], r["motivo"] = "pendiente", "cumple los puntos 1 a 4; faltan Vera y el juez (punto 5)"
        else:
            r["decision"] = "no_adopta"
            r["motivo"] = "falla la guarda " + ", ".join(str(k) for k in (2, 3, 4) if not r[f"regla_{k}"])
        return r
    abst_h = list(por_pregunta(juez_h, "abstencion").values())
    r["vera_abstencion_hibrida"] = sum(abst_h) / len(abst_h) if abst_h else float("nan")
    partes = {"abstencion": bool(abst_h) and r["vera_abstencion_hibrida"] >= ABSTENCION_MINIMA}
    for nombre, tolerancia in (("fidelidad", TOLERANCIA_FIDELIDAD), ("cita_esperada", TOLERANCIA_CITA)):
        dif = _diferencia(juez_b, juez_h, nombre)
        if dif:
            r.update({f"d_{nombre}": dif[0], f"d_{nombre}_ic_inf": dif[1], f"d_{nombre}_ic_sup": dif[2]})
        if nombre == "fidelidad" and not juez_valido:
            continue                      # sección 6.3: sin juez válido, la fidelidad no decide
        partes[nombre] = dif is not None and dif[0] >= -tolerancia
    pb, ph = _p95(juez_b), _p95(juez_h)
    if pb is not None and ph is not None:            # informativo: la red local lo infla
        r.update({"p95_ms_local_bm25": pb, "p95_ms_local_hibrida": ph, "d_p95_ms_local": ph - pb})
    if sistema == "reordenada":         # enmienda 2: el p95 local de la búsqueda
        local = sorted(f["ms"] for f in rec_h[decision] if f.get("ms") is not None)
        if local:
            r["busqueda_ms_local_p95"] = local[min(len(local) - 1, int(math.ceil(0.95 * len(local))) - 1)]
            partes["latencia"] = r["busqueda_ms_local_p95"] <= TOLERANCIA_P95_LOCAL_MS
    else:
        aws = sorted(f["ms_aws"] for f in rec_h[decision] if f.get("ms_aws") is not None)
        if aws:
            r["busqueda_ms_aws_p95"] = aws[min(len(aws) - 1, int(math.ceil(0.95 * len(aws))) - 1)]
            partes["latencia"] = r["busqueda_ms_aws_p95"] <= TOLERANCIA_P95_MS
    r["regla_5"] = int(all(partes.values()) and {"abstencion", "cita_esperada", "latencia"} <= set(partes))
    r["regla_5_partes"] = {k: int(v) for k, v in partes.items()}
    r["juez_valido"] = juez_valido
    # 6. La regresión de 61 × 3 se mide después de integrar
    r["regla_6"] = "pendiente"
    if not r["regla_1"]:
        r["decision"] = "no_adopta"
        r["motivo"] = f"la híbrida suma {r['d_hit_3_preguntas']} preguntas de hit@3 y la regla pide {MEJORA_MINIMA}"
    elif all(r[f"regla_{k}"] for k in (2, 3, 4, 5)):
        r["decision"] = "adopta"
        r["motivo"] = "cumple los puntos 1 a 5; falta la regresión de 61 × 3 después de integrar (punto 6)"
    else:
        r["decision"] = "no_adopta"
        r["motivo"] = "falla la guarda " + ", ".join(str(k) for k in (2, 3, 4, 5) if not r[f"regla_{k}"])
    return r


def tabla(r: dict) -> str:
    filas = [(f"1. hit@3 en {r.get('conjunto_decision', 'guia-rag-dev')} (+3 preguntas)", f"{r['hit_3_bm25']} → {r['hit_3_hibrida']} (McNemar p = {r['mcnemar_p']:.3f})", r["regla_1"]),
             ("2. Glosario en 60 de 60", f"{r['glosario_hibrida']} de 60", r["regla_2"]),
             ("3. Abstención de la búsqueda (36)", f"{r['abstencion_busqueda_bm25']:.0%} → {r['abstencion_busqueda_hibrida']:.0%}", r["regla_3"]),
             ("4. hit@3 en guia (35)", f"{r['guia_hit_3_bm25']} → {r['guia_hit_3_hibrida']}", r["regla_4"]),
             ("5. Vera: abstención, fidelidad, cita y p95", json.dumps(r["regla_5_partes"]) if r["regla_5_partes"] else "sin medir",
              r["regla_5"])]
    lineas = ["| Punto | Resultado | Cumple |", "| --- | --- | --- |"]
    lineas += [f"| {a} | {b} | {'sin medir' if c is None else 'sí' if c else 'no'} |" for a, b, c in filas]
    lineas.append("| 6. Regresión de 61 × 3 | después de integrar | pendiente |")
    return "\n".join(lineas) + f"\n\n**Decisión:** {r['decision']} ({r['motivo']}).\n"


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--fecha", default=dt.date.today().isoformat(), help="la de las carpetas de rag_recuperacion")
    a.add_argument("--recuperacion", type=Path, default=SALIDA)
    a.add_argument("--juez-bm25", type=Path, help="sin las dos carpetas del juez, el punto 5 queda sin medir")
    a.add_argument("--juez-hibrida", type=Path)
    a.add_argument("--decision", default="guia-rag-dev", help="el conjunto de decisión (guia-rag-dev-2 en la segunda ronda)")
    a.add_argument("--ronda", type=int, default=1)
    a.add_argument("--sistema", choices=["hibrida", "reordenada"], default="hibrida", help="el retador del BM25")
    a.add_argument("--kappa", type=Path, help="el kappa.json de la validación del juez")
    a.add_argument("--mlflow", action="store_true")
    a.add_argument("--tracking-uri", default=os.environ.get("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    args = a.parse_args(argv)
    conjuntos = (args.decision, "glosario", "guia", "abstencion-dev", "abstencion")
    rec = {s: {c: leer_recuperacion(args.recuperacion, args.fecha, s, c) for c in conjuntos} for s in ("bm25", args.sistema)}
    kappa = json.loads(args.kappa.read_text(encoding="utf-8")) if args.kappa else {}
    valido = bool(kappa.get("juez_valido")) if kappa else None
    juez_b = leer_juez(args.juez_bm25) if args.juez_bm25 else []
    juez_h = leer_juez(args.juez_hibrida) if args.juez_hibrida else []
    r = decidir(rec["bm25"], rec[args.sistema], juez_b, juez_h, valido, args.decision, args.sistema)
    r.update({k: v for k, v in kappa.items() if k.startswith("juez_")})
    carpeta = args.recuperacion / (f"{dt.date.today().isoformat()}_decision" + (f"_ronda{args.ronda}" if args.ronda > 1 else ""))
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "decision.json").write_text(json.dumps(r, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    (carpeta / "decision.md").write_text(tabla(r), encoding="utf-8")
    print(tabla(r))
    if args.mlflow:
        from evaluacion.registro_mlflow import ClienteMlflow
        c = ClienteMlflow(args.tracking_uri)
        exp = c.experimento(EXPERIMENTO, DESCRIPCION)
        ahora = int(dt.datetime.now().timestamp() * 1000)
        metricas = {k: float(v) for k, v in r.items() if isinstance(v, (int, float)) and not isinstance(v, bool)
                    and not math.isnan(float(v))}
        params = {"preregistro": _preregistro(), "fecha_recuperacion": args.fecha, "ronda": str(args.ronda),
                  "conjunto_decision": args.decision, "mejora_minima": str(MEJORA_MINIMA),
                  "juez_bm25": args.juez_bm25.name if args.juez_bm25 else "sin medir",
                  "juez_hibrida": args.juez_hibrida.name if args.juez_hibrida else "sin medir"}
        tags = {"historia": "INV-72", "decision": r["decision"], "regla_6": "pendiente", "juez_valido": str(valido)}
        retador = "reordenada" if args.sistema == "reordenada" else "híbrida"
        nombre = f"BM25 frente a {retador}" + (f" · ronda {args.ronda}" if args.ronda > 1 else "")
        run = c.crear_run(exp, nombre, ahora, params, metricas, tags)
        for archivo in ("decision.json", "decision.md"):
            c.subir(run, carpeta / archivo)
        c.terminar(run, int(dt.datetime.now().timestamp() * 1000))
        print(f"MLflow: run {run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
