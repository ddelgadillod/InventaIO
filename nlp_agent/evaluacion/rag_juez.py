"""
Las métricas de generación al estilo de RAGAS y las de la cita, con un juez (INV-72, docs/INV-72-rag-hibrido.md,
secciones 6.3, 6.4 y 9.2).

    cd nlp_agent
    bash ../scripts/ollama_wsl.sh iniciar                                   # el juez es local (llama3.1:8b)
    AWS_PROFILE=inventaio-spike python -m evaluacion.rag_juez calificar \\
        ../evidencias/resultados-agente/<fecha>_<entorno>/qwen.qwen3-32b-v1_0_nube_real.jsonl --mlflow

Lee un archivo de resultados del arnés (`evaluacion.correr` sobre guia-rag-dev) y, por cada respuesta:

- **Fidelidad** (Es et al., 2024): el juez parte la respuesta en afirmaciones y marca cuáles respalda el contexto
  que recibió Vera (los fragmentos y los resultados de las herramientas).
- **Relevancia de la respuesta:** el juez escribe 3 preguntas que la respuesta contesta; es el coseno promedio
  (embeddings) con la pregunta original, y 0 si la respuesta es evasiva.
- **Precisión del contexto:** el juez marca qué contextos sirven para la respuesta de referencia; es la precisión
  promedio sobre las posiciones de los que sirven.
- **Recall del contexto:** las afirmaciones de la respuesta de referencia atribuibles al contexto.
- **Similitud semántica** (Risch et al., 2021): el coseno entre la respuesta y la de referencia.
- **Cita** (Gao et al., 2023, ALCE): presencia y sección esperada (deterministas); recall (la sección citada respalda
  todas las afirmaciones) y precisión (respalda al menos una), con el juez.

Las respuestas del juez se guardan en una caché en disco: una corrida larga se puede cortar y retomar. Con
--mlflow, las métricas (prefijo `rag_`) se suman al run del arnés que ya registró ese archivo.
"""
import argparse
import asyncio
import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from evaluacion import rag_estadistica as est

RAIZ = Path(__file__).resolve().parents[2]
CACHE = RAIZ / "evidencias" / "rag" / "juez-cache.jsonl"
SALIDA = RAIZ / "evidencias" / "rag"
# Formulario del 1-dic: Gemma 3 12B tardaba 55 s por llamada en la GPU de 8 GB (unas 17 h); Llama 3.1 8B, 3 s
MODELO_JUEZ = "llama3.1:8b"
OLLAMA = "http://127.0.0.1:11434"
CITA = re.compile(r"\n?Fuente: Guía de uso, sección (\d+\.\d+)[^\n]*")
MAX_CONTEXTO_DATOS = 3000          # caracteres de un resultado de datos en el contexto del juez (num_ctx 8192)
# La primera corrida del 1-dic se cortó: con salida JSON, Llama 3.1 8B a veces genera una lista sin fin. Tope de tokens
# por respuesta y de tiempo por llamada; si una respuesta falla, se anota y se sigue
MAX_TOKENS_JUEZ = 1024
ESPERA_JUEZ_S = 180

# --- Los prompts del juez (en español; su huella va a MLflow) ---

EXTRAER = """Divide la respuesta en afirmaciones atómicas. Cada afirmación dice un solo hecho y se entiende sola, sin \
pronombres que dependan de otra. No incluyas saludos, ofrecimientos («¿quieres que…?») ni la línea de la fuente. Si la \
respuesta solo dice que no tiene esa información, devuelve una lista vacía.

Pregunta: {pregunta}

Respuesta:
{respuesta}"""

VERIFICAR = """Para cada afirmación, decide si el contexto la respalda. Marca «respaldada» solo si se deduce \
directamente del contexto; si el contexto no la menciona o la contradice, no está respaldada. No uses lo que sabes por \
fuera del contexto.

Contexto:
{contexto}

Afirmaciones:
{afirmaciones}"""

RELEVANCIA = """Escribe 3 preguntas distintas, en español y como las haría un usuario de la aplicación, que esta \
respuesta contesta. Marca «evasiva» si la respuesta es vaga o no se compromete (por ejemplo «no estoy seguro», «depende» \
o solo ofrece buscar otra cosa).

Respuesta:
{respuesta}"""

PRECISION = """Pregunta: {pregunta}

Respuesta de referencia: {referencia}

Para cada contexto numerado, decide si sirve para llegar a la respuesta de referencia.

Contextos:
{contextos}"""

RECALL = """Divide la respuesta de referencia en afirmaciones atómicas y decide para cada una si se puede atribuir al \
contexto (si el contexto la dice o la implica directamente).

Respuesta de referencia: {referencia}

Contexto:
{contexto}"""

ESQUEMAS = {
    "extraer": {"type": "object", "properties": {"afirmaciones": {"type": "array", "items": {"type": "string"}}},
                "required": ["afirmaciones"]},
    "verificar": {"type": "object", "properties": {"veredictos": {"type": "array", "items": {
        "type": "object", "properties": {"numero": {"type": "integer"}, "respaldada": {"type": "boolean"},
                                         "razon": {"type": "string"}}, "required": ["numero", "respaldada"]}}},
                  "required": ["veredictos"]},
    "relevancia": {"type": "object", "properties": {"preguntas": {"type": "array", "items": {"type": "string"}},
                                                    "evasiva": {"type": "boolean"}}, "required": ["preguntas", "evasiva"]},
    "precision": {"type": "object", "properties": {"veredictos": {"type": "array", "items": {
        "type": "object", "properties": {"numero": {"type": "integer"}, "sirve": {"type": "boolean"}},
        "required": ["numero", "sirve"]}}}, "required": ["veredictos"]},
    "recall": {"type": "object", "properties": {"afirmaciones": {"type": "array", "items": {
        "type": "object", "properties": {"afirmacion": {"type": "string"}, "atribuible": {"type": "boolean"}},
        "required": ["afirmacion", "atribuible"]}}}, "required": ["afirmaciones"]},
}


def huella_prompts() -> str:
    texto = json.dumps([EXTRAER, VERIFICAR, RELEVANCIA, PRECISION, RECALL, ESQUEMAS], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(texto.encode()).hexdigest()[:12]


# --- El juez ---

class JuezOllama:
    """El juez local, con salida JSON por esquema, temperatura 0 y semilla fija. Guarda cada respuesta en la caché."""

    def __init__(self, modelo: str = MODELO_JUEZ, url: str = OLLAMA, cache: Path | None = CACHE, num_ctx: int = 8192,
                 max_tokens: int = MAX_TOKENS_JUEZ):
        self.modelo, self.url, self.cache, self.num_ctx, self.max_tokens = modelo, url, cache, num_ctx, max_tokens
        self._memoria: dict[str, dict] = {}
        self.llamadas = self.desde_cache = 0
        self.segundos = 0.0
        if cache and cache.exists():
            for linea in cache.read_text(encoding="utf-8").splitlines():
                x = json.loads(linea)
                self._memoria[x["clave"]] = x["respuesta"]

    def digest(self) -> str | None:
        import httpx
        try:
            r = httpx.post(f"{self.url}/api/show", json={"model": self.modelo}, timeout=10)
            return (r.json().get("details") or {}).get("digest") or r.json().get("digest")
        except Exception:  # noqa: BLE001
            return None

    async def json(self, tipo: str, prompt: str) -> dict:
        clave = hashlib.sha256(f"{self.modelo}\n{tipo}\n{prompt}".encode()).hexdigest()
        if clave in self._memoria:
            self.desde_cache += 1
            return self._memoria[clave]
        import httpx
        inicio = time.perf_counter()
        async with httpx.AsyncClient(timeout=ESPERA_JUEZ_S) as c:
            r = await c.post(f"{self.url}/api/chat", json={
                "model": self.modelo, "stream": False, "format": ESQUEMAS[tipo],
                "messages": [{"role": "system", "content": "Eres un evaluador estricto y preciso. Respondes solo en JSON."},
                             {"role": "user", "content": prompt}],
                "options": {"temperature": 0, "seed": 72, "num_ctx": self.num_ctx, "num_predict": self.max_tokens}})
            r.raise_for_status()
        respuesta = json.loads(r.json()["message"]["content"])
        self.segundos += time.perf_counter() - inicio
        self.llamadas += 1
        self._memoria[clave] = respuesta
        if self.cache:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            with self.cache.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"clave": clave, "modelo": self.modelo, "tipo": tipo, "respuesta": respuesta},
                                    ensure_ascii=False) + "\n")
        return respuesta


# --- Lo que vio Vera ---

@dataclass
class Contexto:
    texto: str
    seccion: str | None = None              # en los fragmentos de la guía, el número de la sección
    es_fragmento: bool = False


@dataclass
class Respuesta:
    id: str
    corrida: int
    pregunta: str
    texto: str
    contextos: list[Contexto]
    sin_respuesta: bool
    referencia: str | None
    secciones_esperadas: list[str] = field(default_factory=list)
    abstiene: bool | None = None
    ms_total: float | None = None
    costo_usd: float | None = None


def contextos_de(resultados: list | None) -> list[Contexto]:
    salida = []
    for r in resultados or []:
        if not isinstance(r, dict):
            continue
        if "fragmentos" in r:
            for f in r["fragmentos"]:
                m = re.match(r"(\d+\.\d+)", f.get("seccion") or "")
                salida.append(Contexto(f"[{f.get('titulo', '')}] {f.get('texto', '')}", m.group(1) if m else None, True))
        elif r.get("resultado") == "sin_resultados" and "consulta" in r:
            continue
        else:
            salida.append(Contexto(json.dumps(r, ensure_ascii=False)[:MAX_CONTEXTO_DATOS]))
    return salida


def leer(ruta: Path, conjunto: str | None = None) -> tuple[dict, list[Respuesta]]:
    """Las respuestas del arnés con su pregunta. El conjunto sale de la meta del archivo (guia-rag-dev-3 en la tercera
    ronda); antes se suponía guia-rag-dev y las respuestas de otro conjunto se descartaban sin aviso."""
    from evaluacion.conjunto import cargar
    lineas = [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]
    meta = lineas[0] if lineas and lineas[0].get("meta") else {}
    conjunto = conjunto or (meta.get("conjunto") or "guia-rag-dev").split(" ")[0]
    preguntas = {p.id: p for p in cargar("local", conjunto).preguntas}
    salida = []
    for x in lineas[1 if meta else 0:]:
        p = preguntas.get(x.get("id"))
        if p is None:
            continue
        salida.append(Respuesta(x["id"], x.get("corrida", 1), p.pregunta, x.get("texto") or "", contextos_de(x.get("resultados")),
                                p.sin_respuesta, p.respuesta_referencia, list(p.seccion_esperada),
                                (x.get("calificacion") or {}).get("abstiene"), x.get("ms_total"), x.get("costo_usd")))
    return meta, salida


# --- Las métricas de una respuesta ---

def _numerada(items: list[str]) -> str:
    return "\n".join(f"{n}. {t}" for n, t in enumerate(items, 1))


def _marcas(veredictos: list[dict], n: int, clave: str) -> list[bool]:
    """Los veredictos del juez en el orden de los ítems; un número que falta cuenta como «no»."""
    por_numero = {v.get("numero"): bool(v.get(clave)) for v in veredictos if isinstance(v, dict)}
    return [por_numero.get(i, False) for i in range(1, n + 1)]


def precision_promedio(sirve: list[bool]) -> float:
    """La precisión del contexto de RAGAS: el promedio de la precisión@k en las posiciones de los que sirven."""
    if not any(sirve):
        return 0.0
    aciertos, total = 0, 0.0
    for k, s in enumerate(sirve, 1):
        if s:
            aciertos += 1
            total += aciertos / k
    return total / sum(sirve)


async def calificar_respuesta(r: Respuesta, juez, embeddings, solo_reglas: bool = False) -> dict:
    from agente.fidelidad import _sin_informacion
    from conocimiento.embeddings import coseno
    cita = CITA.search(r.texto)
    cuerpo = CITA.sub("", r.texto).strip()
    m: dict = {"id": r.id, "corrida": r.corrida, "sin_respuesta": r.sin_respuesta, "ms_total": r.ms_total, "costo_usd": r.costo_usd,
               "cita_presente": int(bool(cita)), "seccion_citada": cita.group(1) if cita else None}
    if r.sin_respuesta:
        m["abstencion"] = int(bool(r.abstiene) if r.abstiene is not None else _sin_informacion(r.texto))
    else:
        m["falsa_abstencion"] = int(_sin_informacion(r.texto))
        m["cita_esperada"] = int(bool(cita) and cita.group(1) in r.secciones_esperadas)
    contexto = "\n\n".join(f"[{n}] {c.texto}" for n, c in enumerate(r.contextos, 1)) or "(sin contexto)"
    if solo_reglas:                     # sin modelo: la abstención, la cita y la latencia (decisión del 2-dic)
        return m

    afirmaciones = (await juez.json("extraer", EXTRAER.format(pregunta=r.pregunta, respuesta=cuerpo)))["afirmaciones"] if cuerpo else []
    m["afirmaciones"] = afirmaciones
    m["contexto"] = contexto
    if afirmaciones:
        v = await juez.json("verificar", VERIFICAR.format(contexto=contexto, afirmaciones=_numerada(afirmaciones)))
        marcas = _marcas(v["veredictos"], len(afirmaciones), "respaldada")
        m["fidelidad"] = sum(marcas) / len(marcas)
        m["veredictos_fidelidad"] = marcas
    if r.sin_respuesta:
        return m

    rel = await juez.json("relevancia", RELEVANCIA.format(respuesta=cuerpo or "(vacía)"))
    q = await embeddings.vector(r.pregunta)
    generadas = [g for g in rel.get("preguntas", [])[:3] if g.strip()]
    cosenos = [coseno(q, await embeddings.vector(g)) for g in generadas]
    m["relevancia"] = 0.0 if rel.get("evasiva") or not cosenos else sum(cosenos) / len(cosenos)
    if cuerpo and r.referencia:
        m["similitud"] = coseno(await embeddings.vector(cuerpo), await embeddings.vector(r.referencia))
    if r.contextos and r.referencia:
        p = await juez.json("precision", PRECISION.format(pregunta=r.pregunta, referencia=r.referencia,
                                                          contextos=_numerada([c.texto for c in r.contextos])))
        m["precision_contexto"] = precision_promedio(_marcas(p["veredictos"], len(r.contextos), "sirve"))
    if r.referencia:
        rc = (await juez.json("recall", RECALL.format(referencia=r.referencia, contexto=contexto)))["afirmaciones"] if r.contextos else []
        m["recall_contexto"] = (sum(bool(a.get("atribuible")) for a in rc) / len(rc)) if rc else 0.0
    if cita and afirmaciones:
        citado = [c.texto for c in r.contextos if c.es_fragmento and c.seccion == cita.group(1)]
        if not citado:
            from conocimiento.bm25 import Indice
            from evaluacion.rag_recuperacion import SECCION
            citado = [f"[{f['titulo']}] {f['texto']}" for f in Indice.desde_archivo().fragmentos
                      if (s := SECCION.search(f.get("seccion") or "")) and s.group(1) == cita.group(1)]
        v = await juez.json("verificar", VERIFICAR.format(contexto="\n\n".join(citado), afirmaciones=_numerada(afirmaciones)))
        marcas = _marcas(v["veredictos"], len(afirmaciones), "respaldada")
        m["cita_recall"], m["cita_precision"] = int(all(marcas)), int(any(marcas))
    return m


# --- El resumen con intervalos (por pregunta primero, sección 6.6) ---

METRICAS_MEDIA = ("fidelidad", "relevancia", "precision_contexto", "recall_contexto", "similitud")
METRICAS_PROPORCION = ("cita_presente", "cita_esperada", "cita_recall", "cita_precision", "abstencion", "falsa_abstencion")


def resumen(filas: list[dict]) -> dict:
    salida: dict[str, float] = {}
    for nombre in METRICAS_MEDIA + METRICAS_PROPORCION:
        grupos: dict[str, list[float]] = {}
        for f in filas:
            if f.get(nombre) is not None:
                grupos.setdefault(f["id"], []).append(float(f[nombre]))
        valores = est.por_pregunta(list(grupos.values()))
        if valores:
            m, lo, hi = est.bootstrap(valores)
            salida.update({f"rag_{nombre}": m, f"rag_{nombre}_ic_inf": lo, f"rag_{nombre}_ic_sup": hi,
                           f"rag_{nombre}_n": len(valores)})
    ms = sorted(f["ms_total"] for f in filas if f.get("ms_total") is not None)
    if ms:
        salida["rag_ms_p50"] = ms[len(ms) // 2]
        salida["rag_ms_p95"] = ms[min(len(ms) - 1, int(math.ceil(0.95 * len(ms))) - 1)]
    costos = [f["costo_usd"] for f in filas if f.get("costo_usd") is not None]
    if costos:
        salida["rag_costo_usd_por_pregunta"] = sum(costos) / len(costos)
    return salida


def por_pregunta(filas: list[dict], nombre: str) -> dict[str, float]:
    """El promedio por pregunta de una métrica, para las diferencias pareadas entre sistemas (rag_comparar)."""
    grupos: dict[str, list[float]] = {}
    for f in filas:
        if f.get(nombre) is not None:
            grupos.setdefault(f["id"], []).append(float(f[nombre]))
    return {i: sum(v) / len(v) for i, v in grupos.items()}


async def calificar(respuestas: list[Respuesta], juez, embeddings, progreso=None, solo_reglas: bool = False) -> list[dict]:
    filas = []
    for n, r in enumerate(respuestas, 1):
        try:
            filas.append(await calificar_respuesta(r, juez, embeddings, solo_reglas))
        except Exception as e:  # noqa: BLE001 — una respuesta del juez cortada o inválida no detiene la corrida
            filas.append({"id": r.id, "corrida": r.corrida, "sin_respuesta": r.sin_respuesta, "error_juez": type(e).__name__})
        if progreso:
            progreso(n, len(respuestas))
    return filas


# --- La validación del juez con personas (sección 6.3) ---

def muestra(archivos: list[Path], n: int = 40, semilla: int = 72) -> list[dict]:
    """`n` juicios de fidelidad al azar, repartidos entre los archivos de veredictos (uno por sistema). La plantilla
    no lleva el veredicto del juez: la persona marca sin verlo."""
    import random
    azar = random.Random(semilla)
    salida = []
    por_archivo = [n // len(archivos) + (k < n % len(archivos)) for k in range(len(archivos))]
    for archivo, cuantos in zip(archivos, por_archivo):
        juicios = []
        for linea in archivo.read_text(encoding="utf-8").splitlines():
            f = json.loads(linea)
            for k, (afirmacion, veredicto) in enumerate(zip(f.get("afirmaciones") or [], f.get("veredictos_fidelidad") or [])):
                juicios.append({"archivo": archivo.parent.name, "id": f["id"], "corrida": f["corrida"], "k": k,
                                "afirmacion": afirmacion, "contexto": f.get("contexto", ""), "juez": bool(veredicto)})
        salida += azar.sample(juicios, min(cuantos, len(juicios)))
    azar.shuffle(salida)
    for i, j in enumerate(salida, 1):
        j["n"] = i
    return salida


def plantilla(juicios: list[dict], ruta: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "juicios"
    ws.append(["n", "afirmación", "contexto que recibió Vera", "¿El contexto la respalda? (sí / no)"])
    for j in juicios:
        ws.append([j["n"], j["afirmacion"], j["contexto"][:3000], ""])
    for col, ancho in zip("ABCD", (5, 60, 110, 18)):
        ws.column_dimensions[col].width = ancho
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E8E8E8")
    for fila in ws.iter_rows(min_row=2):
        for c in fila:
            c.alignment = Alignment(wrap_text=True, vertical="top")
        fila[3].fill = PatternFill("solid", fgColor="FFF7CC")
    dv = DataValidation(type="list", formula1='"sí,no"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"D2:D{len(juicios) + 1}")
    ws.freeze_panes = "B2"
    ayuda = wb.create_sheet("cómo marcar")
    for linea in ("Validación del juez de INV-72 (docs/INV-72-rag-hibrido.md, sección 6.3).",
                  "Para cada afirmación, marca «sí» solo si se deduce directamente del contexto; «no» si el contexto no la "
                  "menciona o la contradice. No uses lo que sabes de la aplicación por fuera del contexto.",
                  "El veredicto del juez no está en este archivo: se compara después."):
        ayuda.append([linea])
    ayuda.column_dimensions["A"].width = 140
    wb.save(ruta)


def kappa_de(juicios: list[dict], marcas: dict[int, str]) -> dict:
    """La concordancia y la kappa de Cohen entre el juez y la persona, con su intervalo."""
    pares = [(j["juez"], marcas[j["n"]].strip().lower() in ("sí", "si", "s")) for j in juicios
             if marcas.get(j["n"], "").strip().lower() in ("sí", "si", "s", "no", "n")]
    k, lo, hi = est.kappa_con_intervalo([a for a, _ in pares], [b for _, b in pares])
    acuerdo = sum(a == b for a, b in pares) / len(pares) if pares else float("nan")
    return {"juez_kappa": k, "juez_kappa_ic_inf": lo, "juez_kappa_ic_sup": hi, "juez_concordancia": acuerdo,
            "juez_juicios": len(pares), "juez_valido": int(k >= 0.6)}


def leer_marcas(ruta: Path) -> dict[int, str]:
    from openpyxl import load_workbook
    ws = load_workbook(ruta, read_only=True)["juicios"]
    return {int(f[0]): str(f[3] or "") for f in ws.iter_rows(min_row=2, values_only=True) if f[0] is not None}


# --- MLflow (sección 9.2) ---

def registrar(cliente, ruta_resultados: Path, meta: dict, r: dict, params: dict, archivos: list[Path]) -> str | None:
    """Suma las métricas al run del arnés que registró este archivo (misma huella SHA-256)."""
    from evaluacion.registro_mlflow import EXPERIMENTO
    huella = hashlib.sha256(ruta_resultados.read_bytes()).hexdigest()
    version = (meta.get("conjunto") or "guia-rag-dev").split(" ")[0]
    exp = cliente.experimento(EXPERIMENTO.format(version=version))
    run_id = cliente.ya_registrado(exp, huella)
    if run_id is None:
        return None
    numericas = {k: float(v) for k, v in r.items() if isinstance(v, (int, float)) and not math.isnan(float(v))}
    cliente.completar(run_id, numericas, {"juez": params["juez_modelo"], "historia_rag": "INV-72"}, params)
    for a in archivos:
        cliente.subir(run_id, a)
    return run_id


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("accion", choices=["calificar", "muestra", "kappa"],
                   help="calificar un archivo del arnés; muestra: la plantilla de 40 juicios; kappa: leer las marcas")
    a.add_argument("resultados", type=Path, nargs="+",
                   help="calificar: el .jsonl del arnés; muestra: los veredictos.jsonl de los dos sistemas; "
                        "kappa: la clave .json y la plantilla marcada .xlsx")
    a.add_argument("--juez", default=MODELO_JUEZ)
    a.add_argument("--cache", type=Path, default=CACHE, help="la caché de las respuestas del juez (para retomar)")
    a.add_argument("--max-tokens", type=int, default=MAX_TOKENS_JUEZ,
                   help="tope de tokens por respuesta del juez; 2048 para retomar las que quedaron truncadas")
    a.add_argument("--embeddings", choices=["titan", "simulado"], default="titan")
    a.add_argument("--solo-reglas", action="store_true",
                   help="solo las métricas sin modelo (abstención, cita y latencia del punto 5), en segundos: el juez sin "
                        "validar no decide la fidelidad (decisión del usuario, 2-dic)")
    a.add_argument("--region", default="us-east-2")
    a.add_argument("--mlflow", action="store_true")
    a.add_argument("--tracking-uri", default=os.environ.get("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    a.add_argument("--salida", type=Path, default=SALIDA)
    args = a.parse_args(argv)
    if args.accion == "muestra":
        juicios = muestra(args.resultados)
        carpeta = args.salida / f"{dt.date.today().isoformat()}_validacion_juez"
        carpeta.mkdir(parents=True, exist_ok=True)
        (carpeta / "clave.json").write_text(json.dumps(juicios, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        plantilla(juicios, carpeta / "INV-72-validacion-juez.xlsx")
        print(f"{len(juicios)} juicios: {carpeta / 'INV-72-validacion-juez.xlsx'} (la clave, aparte, en clave.json)")
        return 0
    if args.accion == "kappa":
        clave, marcada = args.resultados
        r = kappa_de(json.loads(clave.read_text(encoding="utf-8")), leer_marcas(marcada))
        (clave.parent / "kappa.json").write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
        print(f"kappa {r['juez_kappa']:.3f} [{r['juez_kappa_ic_inf']:.3f}, {r['juez_kappa_ic_sup']:.3f}], concordancia "
              f"{r['juez_concordancia']:.3f} en {r['juez_juicios']} juicios: {'válido' if r['juez_valido'] else 'no pasa (< 0,6)'}")
        return 0
    args.resultados = args.resultados[0]
    from conocimiento.embeddings import Simulado, Titan
    embeddings = Simulado() if args.embeddings == "simulado" else Titan(args.region, espera_s=10.0)
    juez = JuezOllama(args.juez, cache=args.cache, max_tokens=args.max_tokens)
    meta, respuestas = leer(args.resultados)
    if not respuestas:
        sys.exit(f"{args.resultados}: ninguna respuesta corresponde a una pregunta de {meta.get('conjunto')}")
    inicio = time.perf_counter()
    filas = asyncio.run(calificar(respuestas, juez, embeddings,
                                  lambda n, t: print(f"\r{n}/{t} respuestas", end="", flush=True), args.solo_reglas))
    print()
    r = resumen(filas)
    r.update({"rag_juez_errores": sum(1 for f in filas if f.get("error_juez")),
              "rag_juez_llamadas": juez.llamadas, "rag_juez_desde_cache": juez.desde_cache,
              "rag_juez_minutos": round((time.perf_counter() - inicio) / 60, 2), "rag_juez_costo_usd": 0.0})
    entorno = meta.get("entorno", args.resultados.parent.name)
    carpeta = args.salida / f"{dt.date.today().isoformat()}_{'reglas' if args.solo_reglas else 'juez'}_{entorno}"
    carpeta.mkdir(parents=True, exist_ok=True)
    veredictos = carpeta / "veredictos.jsonl"
    veredictos.write_text("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in filas), encoding="utf-8")
    resumen_json = carpeta / "resumen_juez.json"
    resumen_json.write_text(json.dumps(r, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for k in ("rag_fidelidad", "rag_relevancia", "rag_precision_contexto", "rag_recall_contexto", "rag_similitud",
              "rag_cita_esperada", "rag_cita_recall"):
        if k in r:
            print(f"{k}: {r[k]:.3f} [{r[k + '_ic_inf']:.3f}, {r[k + '_ic_sup']:.3f}]")
    if args.mlflow:
        from evaluacion.registro_mlflow import ClienteMlflow
        params = {"juez_modelo": args.juez, "juez_digest": str(juez.digest()), "juez_prompts": huella_prompts(),
                  "juez_max_tokens": str(args.max_tokens),
                  "embeddings_juez": embeddings.nombre}
        run = registrar(ClienteMlflow(args.tracking_uri), args.resultados, meta, r, params, [veredictos, resumen_json])
        print(f"MLflow: {'run ' + run if run else 'el archivo no está registrado: correr el arnés con --mlflow primero'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
