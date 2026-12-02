"""
La recuperación de la guía y el glosario, sin modelo (INV-72, docs/INV-72-rag-hibrido.md, secciones 3.4, 6.1, 6.2 y 9.1).

    cd nlp_agent
    # El umbral del coseno, solo con desarrollo: el glosario, guia-dev y abstencion-dev
    AWS_PROFILE=inventaio-spike python -m evaluacion.rag_recuperacion calibrar --mlflow
    # Las métricas de un sistema en uno o varios conjuntos
    AWS_PROFILE=inventaio-spike python -m evaluacion.rag_recuperacion medir --sistema hibrida \\
        --conjunto guia-rag-dev guia glosario abstencion abstencion-dev --mlflow

Es determinista: una sola corrida por sistema y conjunto. Un fragmento es relevante si su sección está en la
sección esperada de la pregunta (en el glosario, si es el fragmento esperado). Si la búsqueda se abstiene, la
pregunta no tiene ningún fragmento: cuenta como falla en las que tienen respuesta y como acierto en las que no.

Los resultados van a evidencias/rag/ (privado) y, con --mlflow, al experimento `rag-recuperacion`.
"""
import argparse
import asyncio
import csv
import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from conocimiento import hibrida as modulo_hibrida
from conocimiento.bm25 import Indice
from conocimiento.embeddings import Simulado, Titan, texto_fragmento
from conocimiento.hibrida import K_RRF, Hibrida
from conocimiento.vectores import VECTORES, cargar
from evaluacion import rag_estadistica as est

RAIZ = Path(__file__).resolve().parents[2]
CONSULTAS_GLOSARIO = RAIZ / "nlp_agent" / "conocimiento" / "consultas_hit3.json"
SALIDA = RAIZ / "evidencias" / "rag"
EXPERIMENTO = "rag-recuperacion"
DESCRIPCION = ("INV-72: la recuperación de la guía y el glosario sin modelo, BM25 frente a la híbrida (BM25 + Titan "
               "Text Embeddings V2). Un run por sistema y conjunto, y la calibración del umbral del coseno. "
               "Definiciones y regla en docs/INV-72-rag-hibrido.md.")
SECCION = re.compile(r"(\d+\.\d+)")
K_MAX = 5
# Sección 3.4: el umbral se calibra solo con desarrollo
POSITIVOS_CALIBRACION = ("glosario", "guia-dev")
NEGATIVOS_CALIBRACION = ("abstencion-dev", "glosario")
# Lo que repite una pregunta de estos conjuntos no se usa para calibrar («a qué hora abre la sucursal los domingos»,
# del glosario, es una de las de aceptación de la abstención)
NO_CALIBRAR_CON = ("abstencion", "guia", "guia-holdout", "guia-rag-dev")
# Enmienda 1 (segunda ronda): guia-rag-dev pasa a desarrollo; la decisión es con guia-rag-dev-2
POSITIVOS_RONDA2 = ("glosario", "guia-dev", "guia-rag-dev")
NEGATIVOS_RONDA2 = ("abstencion-dev", "glosario", "guia-rag-dev")
NO_CALIBRAR_RONDA2 = ("abstencion", "guia", "guia-holdout", "guia-rag-dev-2")
PESOS_BM25 = (1.0, 1.25, 1.5, 2.0, 3.0)
COBERTURAS = (0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8)


@dataclass(frozen=True)
class Item:
    id: str
    texto: str
    sin_respuesta: bool
    secciones: frozenset[str] = frozenset()
    fragmento: str | None = None            # en el glosario, el fragmento esperado

    def relevante(self, f: dict) -> bool:
        if self.fragmento:
            return f["id"] == self.fragmento
        m = SECCION.search(f.get("seccion") or "")
        return bool(m) and m.group(1) in self.secciones


def items(conjunto: str) -> list[Item]:
    if conjunto == "glosario":
        datos = json.loads(CONSULTAS_GLOSARIO.read_text(encoding="utf-8"))
        return ([Item(f"glo-{n:02d}", x["consulta"], False, fragmento=x["esperado"]) for n, x in enumerate(datos["dentro"], 1)]
                + [Item(f"glof-{n:02d}", x if isinstance(x, str) else x["consulta"], True)
                   for n, x in enumerate(datos["fuera"], 1)])
    from evaluacion.conjunto import cargar as cargar_conjunto
    salida = []
    for p in cargar_conjunto("local", conjunto).preguntas:
        if p.sin_respuesta or p.abstencion:
            salida.append(Item(p.id, p.pregunta, True))
        elif p.seccion_esperada:
            salida.append(Item(p.id, p.pregunta, False, frozenset(p.seccion_esperada)))
    return salida


def huella_conjunto(conjunto: str) -> str:
    ruta = CONSULTAS_GLOSARIO if conjunto == "glosario" else RAIZ / "nlp_agent/evaluacion/conjuntos" / conjunto / "preguntas.json"
    return hashlib.sha256(ruta.read_bytes()).hexdigest()[:12]


# --- Las dos búsquedas, con lo que necesitan las métricas ---

def buscar_bm25(indice: Indice, texto: str) -> dict:
    ranking = indice.buscar(texto, K_MAX)
    pasa = bool(indice.responde(texto))
    mejor = ranking[0] if ranking else None
    return {"ranking": [e.fragmento for e in ranking] if pasa else [], "pasa": pasa, "modo": "bm25",
            "puntaje": mejor.puntaje if mejor else 0.0,
            "cobertura": round(indice.cobertura(texto, mejor.fragmento["id"]), 4) if mejor else 0.0,
            "candidatos": [(e.fragmento["id"], e.puntaje) for e in ranking]}


async def buscar_hibrida(h: Hibrida, texto: str) -> dict:
    b = await h.buscar(texto, K_MAX)
    return {"ranking": [e.fragmento for e in b.encontrados], "pasa": bool(b.encontrados), "modo": b.modo,
            "puntaje": round(b.coseno_max, 4) if b.coseno_max is not None else None, "pasa_bm25": b.pasa_bm25,
            "pasa_coseno": b.pasa_coseno, "ms": round(b.ms, 1), "error": b.error,
            "ms_aws": round(b.ms_aws, 1) if b.ms_aws is not None else None,
            "candidatos": [(i, round(p, 6)) for i, p in b.fusion[:K_MAX]],
            "cosenos": [(i, round(c, 4)) for i, c in b.cosenos[:K_MAX]]}


async def buscar_reordenada(r, texto: str) -> dict:
    """Tercera ronda (enmienda 2): la híbrida sin umbral da los candidatos y Qwen elige hasta 3 o ninguno."""
    b = await r.buscar(texto)
    return {"ranking": [e.fragmento for e in b.encontrados], "pasa": bool(b.encontrados), "modo": b.modo, "puntaje": None,
            "ms": round(b.ms, 1), "error": b.error, "candidatos": b.candidatos, "elegidos": b.elegidos,
            "tokens_entrada": b.tokens_entrada, "tokens_salida": b.tokens_salida}


# --- Las métricas de una pregunta (sección 6.1) ---

def medir(item: Item, ranking: list[dict], n_relevantes: int) -> dict:
    rel = [item.relevante(f) for f in ranking[:K_MAX]]
    primero = next((i for i, r in enumerate(rel, 1) if r), None)
    secciones = {m.group(1) for f in ranking[:3] if (m := SECCION.search(f.get("seccion") or ""))}
    dcg = sum(r / math.log2(i + 1) for i, r in enumerate(rel[:3], 1))
    idcg = sum(1 / math.log2(i + 1) for i in range(1, min(3, n_relevantes) + 1))
    return {"hit_1": int(any(rel[:1])), "hit_3": int(any(rel[:3])), "hit_5": int(any(rel[:5])),
            "precision_3": sum(rel[:3]) / 3, "rr": 1 / primero if primero else 0.0,
            "recall_3": (len(secciones & item.secciones) / len(item.secciones)) if item.secciones else float(any(rel[:3])),
            "ndcg_3": dcg / idcg if idcg else 0.0}


def resumen(filas: list[dict]) -> dict:
    """Las métricas del conjunto con sus intervalos (secciones 6.1, 6.2 y 6.6)."""
    con = [f for f in filas if not f["sin_respuesta"]]
    sin = [f for f in filas if f["sin_respuesta"]]
    salida: dict[str, float] = {"preguntas_con_respuesta": len(con), "preguntas_sin_respuesta": len(sin)}

    def proporcion(nombre, aciertos, n):
        p, lo, hi = est.wilson(aciertos, n)
        salida.update({nombre: p, f"{nombre}_ic_inf": lo, f"{nombre}_ic_sup": hi})

    def media(nombre, valores):
        m, lo, hi = est.bootstrap(valores)
        salida.update({nombre: m, f"{nombre}_ic_inf": lo, f"{nombre}_ic_sup": hi})

    if con:
        for k in ("hit_1", "hit_3", "hit_5"):
            proporcion(k, sum(f[k] for f in con), len(con))
        media("precision_3", [f["precision_3"] for f in con])
        media("recall_3", [f["recall_3"] for f in con])
        media("mrr", [f["rr"] for f in con])
        media("ndcg_3", [f["ndcg_3"] for f in con])
        proporcion("falsas_abstenciones", sum(not f["pasa"] for f in con), len(con))
    if sin:
        proporcion("abstencion", sum(not f["pasa"] for f in sin), len(sin))
    puntajes_pos = [f["puntaje"] for f in con if f["puntaje"] is not None]
    puntajes_neg = [f["puntaje"] for f in sin if f["puntaje"] is not None]
    if puntajes_pos and puntajes_neg:
        a, lo, hi = est.auc_con_intervalo(puntajes_pos, puntajes_neg)
        salida.update({"auc": a, "auc_ic_inf": lo, "auc_ic_sup": hi})
    sistema = filas[0].get("sistema") if filas else None
    if sistema in ("hibrida", "reordenada"):
        # cuántas veces se usó el respaldo: el BM25 solo (híbrida) o la híbrida sin reordenar (reordenada)
        salida["respaldo_bm25" if sistema == "hibrida" else "respaldo_hibrida"] = sum(
            1 for f in filas if f.get("modo") != sistema)
        if sistema == "reordenada":
            salida["tokens_entrada"] = sum(f.get("tokens_entrada") or 0 for f in filas)
            salida["tokens_salida"] = sum(f.get("tokens_salida") or 0 for f in filas)
        ms = sorted(f["ms"] for f in filas if f.get("ms") is not None)
        if ms:
            salida["busqueda_ms_p50"] = ms[len(ms) // 2]
            salida["busqueda_ms_p95"] = ms[min(len(ms) - 1, int(math.ceil(0.95 * len(ms))) - 1)]
        aws = sorted(f["ms_aws"] for f in filas if f.get("ms_aws") is not None)
        if aws:                       # la guarda de latencia (formulario del 1-dic): lo que tardaría dentro de AWS
            salida["busqueda_ms_aws_p50"] = aws[len(aws) // 2]
            salida["busqueda_ms_aws_p95"] = aws[min(len(aws) - 1, int(math.ceil(0.95 * len(aws))) - 1)]
    return salida


def n_relevantes(item: Item, fragmentos: list[dict]) -> int:
    return sum(item.relevante(f) for f in fragmentos)


async def evaluar(sistema: str, conjunto: str, indice: Indice, h: Hibrida | None) -> list[dict]:
    filas = []
    for it in items(conjunto):
        if sistema == "bm25":
            r = buscar_bm25(indice, it.texto)
        elif sistema == "reordenada":
            r = await buscar_reordenada(h, it.texto)
        else:
            r = await buscar_hibrida(h, it.texto)
        fila = {"sistema": sistema, "conjunto": conjunto, "id": it.id, "pregunta": it.texto, "sin_respuesta": it.sin_respuesta,
                "esperado": it.fragmento or ",".join(sorted(it.secciones)), **{k: v for k, v in r.items() if k != "ranking"},
                "top": [f["id"] for f in r["ranking"]],
                "relevantes": [int(it.relevante(f)) for f in r["ranking"]]}
        if not it.sin_respuesta:
            fila.update(medir(it, r["ranking"], n_relevantes(it, indice.fragmentos)))
        filas.append(fila)
    return filas


# --- La calibración del umbral (sección 3.4) ---

def items_calibracion() -> list[tuple[str, Item]]:
    """Positivos: las consultas del glosario y guia-dev. Negativos: abstencion-dev y las consultas «fuera» del
    glosario. Nunca el conjunto de decisión ni los de aceptación, ni algo que repita una de sus preguntas."""
    from herramientas.contexto import normal
    prohibidas = {normal(it.texto) for c in NO_CALIBRAR_CON for it in items(c)}
    salida = []
    for conjunto in sorted(set(POSITIVOS_CALIBRACION) | set(NEGATIVOS_CALIBRACION)):
        for it in items(conjunto):
            if normal(it.texto) in prohibidas:
                continue
            if (it.sin_respuesta and conjunto in NEGATIVOS_CALIBRACION) or (not it.sin_respuesta and conjunto in POSITIVOS_CALIBRACION):
                salida.append((conjunto, it))
    return salida


async def calibrar(h: Hibrida) -> dict:
    datos = []
    for conjunto, it in items_calibracion():
        cosenos = await h.cosenos(it.texto)
        datos.append({"conjunto": conjunto, "id": it.id, "positivo": not it.sin_respuesta,
                      "pasa_bm25": bool(h.indice.responde(it.texto)), "coseno": round(cosenos[0][1], 6)})
    elegido = est.umbral_youden([(d["positivo"], d["pasa_bm25"], d["coseno"]) for d in datos])
    pos = [d["coseno"] for d in datos if d["positivo"]]
    neg = [d["coseno"] for d in datos if not d["positivo"]]
    return {"umbral": elegido, "auc_coseno": est.auc(pos, neg), "roc": est.roc(pos, neg), "items": datos}


async def calibrar_ronda2(h: Hibrida) -> dict:
    """Enmienda 1: el peso del BM25 en la fusión y la cobertura que necesita el BM25 cuando el coseno no llega al
    umbral, con desarrollo (el glosario, guia-dev, abstencion-dev y guia-rag-dev de la ronda 1). Gana la combinación
    con más aciertos de hit@3 más abstenciones, con el glosario en 60 de 60 y guia-dev en 15 de 15; a igual suma, la
    mayor cobertura y después el menor peso."""
    from conocimiento.hibrida import fusionar
    from herramientas.contexto import normal
    prohibidas = {normal(it.texto) for c in NO_CALIBRAR_RONDA2 if (RAIZ / "nlp_agent/evaluacion/conjuntos" / c).exists()
                  for it in items(c)}
    por_id = {f["id"]: f for f in h.indice.fragmentos}
    datos = []
    for conjunto in sorted(set(POSITIVOS_RONDA2) | set(NEGATIVOS_RONDA2)):
        for it in items(conjunto):
            if normal(it.texto) in prohibidas:
                continue
            if not ((it.sin_respuesta and conjunto in NEGATIVOS_RONDA2) or (not it.sin_respuesta and conjunto in POSITIVOS_RONDA2)):
                continue
            cosenos = await h.cosenos(it.texto)
            bm25 = [e.fragmento["id"] for e in h.indice.buscar(it.texto, len(h.indice.fragmentos))]
            datos.append({"conjunto": conjunto, "item": it, "cosenos": [i for i, _ in cosenos], "coseno": cosenos[0][1],
                          "bm25": bm25, "pasa_bm25": bool(h.indice.responde(it.texto)),
                          "cobertura": h.indice.cobertura(it.texto, bm25[0]) if bm25 else 0.0})
    rejilla = []
    for peso in PESOS_BM25:
        for cobertura in COBERTURAS:
            aciertos = {"glosario": 0, "guia-dev": 0, "guia-rag-dev": 0}
            abstenciones = negativos = 0
            for d in datos:
                responde = d["coseno"] >= h.umbral or (d["pasa_bm25"] and d["cobertura"] >= cobertura)
                if d["item"].sin_respuesta:
                    negativos += 1
                    abstenciones += not responde
                elif responde:
                    top = [i for i, _ in fusionar(d["bm25"], d["cosenos"], k=h.k_rrf, pesos=(peso, 1.0))[:3]]
                    aciertos[d["conjunto"]] += any(d["item"].relevante(por_id[i]) for i in top)
            rejilla.append({"peso_bm25": peso, "cobertura": cobertura, **{f"hit3_{k}": v for k, v in aciertos.items()},
                            "abstenciones": abstenciones, "negativos": negativos,
                            "suma": sum(aciertos.values()) + abstenciones})
    n_glosario = sum(1 for d in datos if d["conjunto"] == "glosario" and not d["item"].sin_respuesta)
    n_guia_dev = sum(1 for d in datos if d["conjunto"] == "guia-dev")
    validas = [r for r in rejilla if r["hit3_glosario"] == n_glosario and r["hit3_guia-dev"] == n_guia_dev]
    elegida = max(validas, key=lambda r: (r["suma"], r["cobertura"], -r["peso_bm25"])) if validas else None
    return {"elegida": elegida, "rejilla": rejilla, "n_positivos": len(datos) - sum(d["item"].sin_respuesta for d in datos),
            "n_negativos": sum(d["item"].sin_respuesta for d in datos)}


# --- Salida y MLflow ---

def _git_commit() -> str | None:
    from evaluacion.version_agente import _git
    salida = _git("rev-parse", "HEAD")
    return salida.strip() if salida else None


def _preregistro() -> str:
    return hashlib.sha256((RAIZ / "docs" / "INV-72-rag-hibrido.md").read_bytes()).hexdigest()[:12]


def parametros(sistema: str, conjunto: str | None, proveedor_nombre: str, umbral: float | None) -> dict:
    from conocimiento.bm25 import UMBRAL_COBERTURA, UMBRAL_PUNTAJE
    from evaluacion.version_agente import huella_conocimiento
    p = {"sistema": sistema, "umbral_bm25_puntaje": str(UMBRAL_PUNTAJE), "umbral_bm25_cobertura": str(UMBRAL_COBERTURA),
         "huella_conocimiento": str(huella_conocimiento()), "preregistro": _preregistro(), "commit": str(_git_commit())}
    if conjunto:
        p.update({"conjunto": conjunto, "huella_conjunto": huella_conjunto(conjunto)})
    if sistema != "bm25":
        datos = json.loads(VECTORES.read_text(encoding="utf-8")) if VECTORES.exists() else {}
        from conocimiento.hibrida import COBERTURA_SIN_COSENO, PESO_BM25
        p.update({"embeddings": proveedor_nombre, "dimensiones": str(datos.get("dimensiones")), "region": str(datos.get("region")),
                  "k_rrf": str(K_RRF), "umbral_coseno": str(umbral), "peso_bm25": str(PESO_BM25),
                  "cobertura_sin_coseno": str(COBERTURA_SIN_COSENO)})
    return p


def escribir(carpeta: Path, nombre: str, filas: list[dict], extra: dict) -> list[Path]:
    carpeta.mkdir(parents=True, exist_ok=True)
    tabla = carpeta / f"{nombre}_por_pregunta.csv"
    columnas = sorted({k for f in filas for k in f}, key=lambda k: (k not in ("id", "pregunta", "esperado"), k))
    with tabla.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columnas)
        w.writeheader()
        for f in filas:
            w.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in f.items()})
    resumen_json = carpeta / f"{nombre}_resumen.json"
    resumen_json.write_text(json.dumps(extra, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    return [tabla, resumen_json]


def registrar(cliente, nombre: str, params: dict, metricas: dict, archivos: list[Path], conjunto: str | None,
              historia: str = "INV-72") -> str:
    exp = cliente.experimento(EXPERIMENTO, DESCRIPCION)
    ahora = int(dt.datetime.now().timestamp() * 1000)
    numericas = {k: float(v) for k, v in metricas.items() if isinstance(v, (int, float)) and not math.isnan(float(v))}
    run_id = cliente.crear_run(exp, nombre, ahora, params, numericas, {"historia": historia, "tipo": "rag-recuperacion"})
    if conjunto:
        cliente.dataset(run_id, conjunto, huella_conjunto(conjunto),
                        "https://github.com/ddelgadillod/InventaIO/tree/develop/nlp_agent/evaluacion/conjuntos")
    for a in archivos:
        cliente.subir(run_id, a)
    cliente.terminar(run_id, int(dt.datetime.now().timestamp() * 1000))
    return run_id


def _proveedor(nombre: str, region: str):
    return Simulado() if nombre == "simulado" else Titan(region)


def _hibrida(proveedor, umbral: float | None) -> Hibrida:
    indice = Indice.desde_archivo()
    if isinstance(proveedor, Simulado):
        vectores = {f["id"]: proveedor.vector_sincrono(texto_fragmento(f)) for f in indice.fragmentos}
    else:
        _, vectores = cargar()
    return Hibrida(indice, vectores, proveedor, umbral, espera_s=10.0)


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("accion", choices=["calibrar", "medir"])
    a.add_argument("--sistema", choices=["bm25", "hibrida", "reordenada"], default="hibrida")
    a.add_argument("--conjunto", nargs="+", default=["guia-rag-dev"])
    a.add_argument("--proveedor", choices=["titan", "simulado"], default="titan")
    a.add_argument("--region", default="us-east-2")
    a.add_argument("--umbral", type=float, help="el umbral del coseno; por defecto, el calibrado en conocimiento/hibrida.py")
    a.add_argument("--ronda", type=int, choices=[1, 2, 3], default=1,
                   help="calibrar: 1, el umbral del coseno; 2, el peso del BM25 y la cobertura sin coseno (enmienda 1)")
    a.add_argument("--mlflow", action="store_true")
    a.add_argument("--tracking-uri", default=os.environ.get("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    a.add_argument("--salida", type=Path, default=SALIDA)
    args = a.parse_args(argv)
    proveedor = _proveedor(args.proveedor, args.region)
    hoy = dt.date.today().isoformat()
    cliente = None
    if args.mlflow:
        if not args.tracking_uri.startswith(("http://127.0.0.1", "http://localhost", "sqlite:", "file:")):
            sys.exit("El registro es local: usa el servidor de scripts/mlflow_wsl.sh")
        from evaluacion.registro_mlflow import ClienteMlflow
        cliente = ClienteMlflow(args.tracking_uri)

    if args.accion == "calibrar" and args.ronda == 2:
        h = _hibrida(proveedor, args.umbral if args.umbral is not None else modulo_hibrida.UMBRAL_COSENO)
        r = asyncio.run(calibrar_ronda2(h))
        e = r["elegida"]
        print(f"Peso del BM25 {e['peso_bm25']}, cobertura sin coseno {e['cobertura']}: glosario {e['hit3_glosario']}, "
              f"guia-dev {e['hit3_guia-dev']}, guia-rag-dev {e['hit3_guia-rag-dev']}, abstención "
              f"{e['abstenciones']}/{e['negativos']} (suma {e['suma']})")
        archivos = escribir(args.salida / f"{hoy}_calibracion_ronda2", "calibracion_ronda2", r["rejilla"], r)
        if cliente:
            params = parametros("hibrida", None, proveedor.nombre, h.umbral)
            params.update({"ronda": "2", "calibracion_positivos": ",".join(POSITIVOS_RONDA2),
                           "calibracion_negativos": ",".join(NEGATIVOS_RONDA2)})
            run = registrar(cliente, "calibración de la segunda ronda (peso del BM25 y cobertura)", params,
                            {"peso_bm25": e["peso_bm25"], "cobertura_sin_coseno": e["cobertura"], "suma": e["suma"],
                             "hit3_glosario": e["hit3_glosario"], "hit3_guia_dev": e["hit3_guia-dev"],
                             "hit3_guia_rag_dev": e["hit3_guia-rag-dev"], "abstenciones": e["abstenciones"]}, archivos, None)
            print(f"MLflow: run {run}")
        return 0

    if args.accion == "calibrar":
        h = _hibrida(proveedor, None)
        r = asyncio.run(calibrar(h))
        u = r["umbral"]
        print(f"Umbral del coseno: {u['umbral']:.4f} (Youden {u['youden']:.3f}, sensibilidad {u['sensibilidad']:.3f}, "
              f"falsos positivos {u['falsos_positivos']:.3f}, margen {u['margen']:.4f}); AUC del coseno {r['auc_coseno']:.3f}; "
              f"regla completa: sensibilidad {u['regla_completa_sensibilidad']:.3f}, falsos positivos "
              f"{u['regla_completa_falsos_positivos']:.3f}")
        archivos = escribir(args.salida / f"{hoy}_calibracion", "calibracion", r["items"], r)
        if cliente:
            params = parametros("hibrida", None, proveedor.nombre, u["umbral"])
            params["calibracion_positivos"] = ",".join(POSITIVOS_CALIBRACION)
            params["calibracion_negativos"] = "abstencion-dev,glosario (fuera)"
            run = registrar(cliente, "calibración del umbral del coseno", params,
                            {"umbral_coseno": u["umbral"], "youden": u["youden"], "sensibilidad": u["sensibilidad"],
                             "falsos_positivos": u["falsos_positivos"], "auc_coseno": r["auc_coseno"],
                             "negativos_que_pasa_bm25": u["negativos_que_pasa_bm25"], "margen": u["margen"],
                             "regla_completa_sensibilidad": u["regla_completa_sensibilidad"],
                             "regla_completa_falsos_positivos": u["regla_completa_falsos_positivos"]}, archivos, None)
            print(f"MLflow: run {run}")
        return 0

    umbral = args.umbral if args.umbral is not None else modulo_hibrida.UMBRAL_COSENO
    indice = Indice.desde_archivo()
    h = _hibrida(proveedor, umbral) if args.sistema != "bm25" else None
    if args.sistema == "reordenada":
        from conocimiento.reordenar import Reordenador
        from core.config import Settings
        from llm.bedrock import ClienteBedrock
        h = Reordenador(h, ClienteBedrock(Settings(LLM_PROVEEDOR="bedrock", BEDROCK_REGION=args.region)))
    # Todos los conjuntos en un mismo bucle de eventos: el cliente de Bedrock del reordenador queda ligado al bucle
    # en que se creó, y con un bucle por conjunto la primera llamada de cada uno fallaba (desarrollo, 1-dic)
    async def todos():
        return {c: await evaluar(args.sistema, c, indice, h) for c in args.conjunto}
    por_conjunto = asyncio.run(todos())
    for conjunto in args.conjunto:
        filas = por_conjunto[conjunto]
        r = resumen(filas)
        nombre = f"{args.sistema}_{conjunto}"
        archivos = escribir(args.salida / f"{hoy}_{nombre}", nombre, filas, r)
        texto = ", ".join(f"{k} {r[k]:.3f}" for k in ("hit_3", "mrr", "ndcg_3", "abstencion", "auc") if k in r)
        print(f"{args.sistema} · {conjunto}: {texto}")
        if cliente:
            params = {**parametros(args.sistema, conjunto, proveedor.nombre, umbral), "ronda": str(args.ronda)}
            nombre_run = f"{args.sistema} · {conjunto}" + (f" · ronda {args.ronda}" if args.ronda > 1 else "")
            run = registrar(cliente, nombre_run, params, r, archivos, conjunto)
            print(f"  MLflow: run {run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
