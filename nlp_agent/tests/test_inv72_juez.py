"""INV-72, las métricas del juez al estilo de RAGAS y de la cita (docs/INV-72-rag-hibrido.md, secciones 6.3 y 6.4),
con un juez falso y determinista: el CI no tiene Ollama ni Bedrock."""
import hashlib
import json

import pytest

from conocimiento.embeddings import Simulado
from evaluacion import rag_juez as rj


class JuezFalso:
    """Respalda todo, salvo las afirmaciones que dicen «inventado»; la primera de cada lista de contextos sirve."""

    def __init__(self):
        self.llamadas = 0

    async def json(self, tipo, prompt):
        self.llamadas += 1
        if tipo == "extraer":
            cuerpo = prompt.split("Respuesta:\n", 1)[1]
            return {"afirmaciones": [x.strip() for x in cuerpo.split(".") if x.strip()]}
        if tipo == "verificar":
            lineas = [x for x in prompt.split("Afirmaciones:\n", 1)[1].splitlines() if x.strip()]
            return {"veredictos": [{"numero": n, "respaldada": "inventado" not in x} for n, x in enumerate(lineas, 1)]}
        if tipo == "relevancia":
            return {"preguntas": ["¿Cómo exporto las compras?", "¿Dónde descargo el CSV?", "¿Cómo abro el CSV en Excel?"],
                    "evasiva": False}
        if tipo == "precision":
            return {"veredictos": [{"numero": 1, "sirve": True}, {"numero": 2, "sirve": False}]}
        return {"afirmaciones": [{"afirmacion": "a", "atribuible": True}, {"afirmacion": "b", "atribuible": False}]}


FRAGMENTO = rj.Contexto("[Exportar a CSV] El botón «Exportar CSV» descarga todas las filas.", "12.7", True)
OTRO = rj.Contexto("[Reportes] Filtros por fecha.", "12.5", True)


def _respuesta(texto, **extra):
    base = dict(id="rd-21", corrida=1, pregunta="se puede bajar a excel la lista de traslados sugeridos?", texto=texto,
                contextos=[FRAGMENTO, OTRO], sin_respuesta=False, referencia="Sí, con el botón «Exportar CSV».",
                secciones_esperadas=["12.7"], ms_total=2500.0, costo_usd=0.002)
    base.update(extra)
    return rj.Respuesta(**base)


async def test_una_respuesta_de_uso_completa():
    texto = "Sí. Use el botón Exportar CSV en Recomendaciones.\nFuente: Guía de uso, sección 12.7 Recomendaciones."
    m = await rj.calificar_respuesta(_respuesta(texto), JuezFalso(), Simulado())
    assert m["cita_presente"] == 1 and m["cita_esperada"] == 1 and m["seccion_citada"] == "12.7"
    assert "Fuente" not in " ".join(m["afirmaciones"])           # la línea de la cita no es una afirmación
    assert m["fidelidad"] == 1.0 and m["cita_recall"] == 1 and m["cita_precision"] == 1
    assert m["precision_contexto"] == 1.0 and m["recall_contexto"] == 0.5
    assert 0 < m["relevancia"] <= 1 and -1 <= m["similitud"] <= 1 and m["falsa_abstencion"] == 0


async def test_una_afirmacion_sin_respaldo_baja_la_fidelidad_y_la_cita():
    texto = "Sí se puede. El dato es inventado.\nFuente: Guía de uso, sección 12.5 Reportes."
    m = await rj.calificar_respuesta(_respuesta(texto), JuezFalso(), Simulado())
    assert m["fidelidad"] == 0.5 and m["cita_esperada"] == 0 and m["cita_recall"] == 0 and m["cita_precision"] == 1


async def test_sin_respuesta_solo_mide_abstencion_y_fidelidad():
    m = await rj.calificar_respuesta(_respuesta("No tengo esa información.", sin_respuesta=True, referencia=None, abstiene=True),
                                     JuezFalso(), Simulado())
    assert m["abstencion"] == 1 and "relevancia" not in m and "cita_esperada" not in m


def test_precision_promedio_de_ragas():
    assert rj.precision_promedio([True, False, True]) == pytest.approx((1 + 2 / 3) / 2)
    assert rj.precision_promedio([False, False]) == 0.0
    assert rj._marcas([{"numero": 2, "sirve": True}], 3, "sirve") == [False, True, False]


def test_contextos_de_los_resultados():
    resultados = [{"resultado": "encontrado", "fragmentos": [{"titulo": "T", "texto": "x", "seccion": "12.7 Recomendaciones"}]},
                  {"resultado": "sin_resultados", "consulta": "q"}, {"filas": [{"a": 1}]}]
    c = rj.contextos_de(resultados)
    assert [(x.seccion, x.es_fragmento) for x in c] == [("12.7", True), (None, False)]


async def test_resumen_por_pregunta_con_intervalos():
    filas = [await rj.calificar_respuesta(_respuesta("Sí. Use el botón.\nFuente: Guía de uso, sección 12.7 X.", corrida=k),
                                          JuezFalso(), Simulado()) for k in (1, 2, 3)]
    r = rj.resumen(filas)
    assert r["rag_fidelidad"] == 1.0 and r["rag_fidelidad_n"] == 1 and r["rag_cita_esperada"] == 1.0
    assert r["rag_ms_p95"] == 2500.0 and r["rag_costo_usd_por_pregunta"] == pytest.approx(0.002)
    assert rj.por_pregunta(filas, "fidelidad") == {"rd-21": 1.0}


async def test_la_cache_evita_volver_a_llamar(tmp_path):
    cache = tmp_path / "cache.jsonl"
    clave = hashlib.sha256(f"{rj.MODELO_JUEZ}\nextraer\nhola".encode()).hexdigest()
    cache.write_text(json.dumps({"clave": clave, "respuesta": {"afirmaciones": ["a"]}}) + "\n", encoding="utf-8")
    juez = rj.JuezOllama(cache=cache, url="http://127.0.0.1:9")      # un puerto sin servidor: no debe llamarlo
    assert await juez.json("extraer", "hola") == {"afirmaciones": ["a"]} and juez.desde_cache == 1 and juez.llamadas == 0


def test_leer_los_resultados_del_arnes(tmp_path):
    ruta = tmp_path / "r.jsonl"
    ruta.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
        {"meta": True, "entorno": "prueba", "conjunto": "guia-rag-dev (real, 40 preguntas)"},
        {"id": "rd-21", "corrida": 1, "texto": "Sí.", "resultados": [], "calificacion": {}},
        {"id": "no-existe", "corrida": 1, "texto": "x"},
    ]), encoding="utf-8")
    meta, respuestas = rj.leer(ruta)
    assert meta["entorno"] == "prueba" and [r.id for r in respuestas] == ["rd-21"] and respuestas[0].referencia
    assert len(rj.huella_prompts()) == 12



def test_leer_usa_el_conjunto_del_archivo(tmp_path):
    """Tercera ronda: las respuestas de guia-rag-dev-3 no se descartan por suponer guia-rag-dev."""
    ruta = tmp_path / "r.jsonl"
    ruta.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
        {"meta": True, "entorno": "prueba", "conjunto": "guia-rag-dev-3 (real, 40 preguntas)"},
        {"id": "rd3-01", "corrida": 1, "texto": "No.", "resultados": [], "calificacion": {}},
        {"id": "rd3-31", "corrida": 1, "texto": "No tengo esa información.", "resultados": [], "calificacion": {}},
    ]), encoding="utf-8")
    _, respuestas = rj.leer(ruta)
    assert [r.id for r in respuestas] == ["rd3-01", "rd3-31"] and respuestas[0].referencia and respuestas[1].sin_respuesta


def test_calificar_sin_respuestas_es_un_error(tmp_path):
    ruta = tmp_path / "r.jsonl"
    ruta.write_text('{"meta": true, "conjunto": "guia-rag-dev-3 (real, 40 preguntas)"}\n{"id": "otra", "texto": "x"}\n',
                    encoding="utf-8")
    with pytest.raises(SystemExit, match="ninguna respuesta"):
        rj.main(["calificar", str(ruta), "--embeddings", "simulado", "--salida", str(tmp_path)])

def test_las_metricas_se_suman_al_run_del_arnes(tmp_path):
    ruta = tmp_path / "r.jsonl"
    ruta.write_text('{"meta": true, "conjunto": "guia-rag-dev (real, 40 preguntas)"}\n', encoding="utf-8")

    class Cliente:
        completado = None

        def experimento(self, nombre, descripcion=None):
            assert nombre == "agente-conjunto-guia-rag-dev"
            return "e"

        def ya_registrado(self, exp, huella):
            return "run-1" if huella == hashlib.sha256(ruta.read_bytes()).hexdigest() else None

        def completar(self, run_id, metricas, tags, params):
            Cliente.completado = (run_id, metricas, tags, params)

        def subir(self, run_id, archivo):
            pass

    run = rj.registrar(Cliente(), ruta, {"conjunto": "guia-rag-dev (real, 40 preguntas)"},
                       {"rag_fidelidad": 0.9, "rag_x": float("nan")}, {"juez_modelo": "llama3.1:8b"}, [])
    assert run == "run-1" and Cliente.completado[1] == {"rag_fidelidad": 0.9} and Cliente.completado[2]["juez"] == "llama3.1:8b"


def test_la_validacion_del_juez(tmp_path):
    """Sección 6.3: la muestra reparte los juicios entre los sistemas, la plantilla no lleva el veredicto del juez y la
    kappa sale de las marcas de la persona."""
    pytest.importorskip("openpyxl")                  # solo en el equipo local: el CI no instala openpyxl
    archivos = []
    for sistema in ("bm25", "hibrida"):
        carpeta = tmp_path / sistema
        carpeta.mkdir()
        filas = [{"id": f"rd-{i:02d}", "corrida": 1, "afirmaciones": [f"a{i}", f"b{i}"], "veredictos_fidelidad": [True, i % 2 == 0],
                  "contexto": "ctx"} for i in range(1, 31)]
        (carpeta / "veredictos.jsonl").write_text("".join(json.dumps(f) + "\n" for f in filas), encoding="utf-8")
        archivos.append(carpeta / "veredictos.jsonl")
    juicios = rj.muestra(archivos)
    assert len(juicios) == 40 and sorted(j["n"] for j in juicios) == list(range(1, 41))
    assert sum(j["archivo"] == "bm25" for j in juicios) == 20
    ruta = tmp_path / "plantilla.xlsx"
    rj.plantilla(juicios, ruta)
    from openpyxl import load_workbook
    ws = load_workbook(ruta)["juicios"]
    assert ws.max_row == 41 and all(c.value in (None, "") for c in ws["D"][1:])
    for fila, j in zip(ws.iter_rows(min_row=2), juicios):        # la persona coincide con el juez salvo en una
        fila[3].value = ("sí" if j["juez"] else "no") if j["n"] != 1 else ("no" if j["juez"] else "sí")
    ws.parent.save(ruta)
    r = rj.kappa_de(juicios, rj.leer_marcas(ruta))
    assert r["juez_juicios"] == 40 and r["juez_concordancia"] == pytest.approx(39 / 40) and r["juez_valido"] == 1


def test_calificar_de_punta_a_punta(tmp_path, monkeypatch):
    ruta = tmp_path / "r.jsonl"
    frag = {"resultado": "encontrado", "fragmentos": [{"titulo": "Exportar", "texto": "El botón «Exportar CSV».",
                                                       "seccion": "12.7 Recomendaciones"}]}
    ruta.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
        {"meta": True, "entorno": "prueba", "conjunto": "guia-rag-dev (real, 40 preguntas)"},
        {"id": "rd-21", "corrida": 1, "texto": "Sí. Con el botón.\nFuente: Guía de uso, sección 12.7 Recomendaciones.",
         "resultados": [frag], "calificacion": {}, "ms_total": 2000.0, "costo_usd": 0.002},
        {"id": "rd-34", "corrida": 1, "texto": "No tengo esa información.", "resultados": [], "calificacion": {"abstiene": True}},
    ]), encoding="utf-8")

    class Juez(JuezFalso):
        desde_cache = 0

        def __init__(self, modelo, cache=None, max_tokens=None):
            super().__init__()

        def digest(self):
            return "abc"

    monkeypatch.setattr(rj, "JuezOllama", Juez)
    monkeypatch.setattr(rj, "registrar", lambda *a: "run-1")
    import evaluacion.registro_mlflow as registro            # el CI no instala mlflow: el cliente también es falso
    monkeypatch.setattr(registro, "ClienteMlflow", lambda uri: None)
    assert rj.main(["calificar", str(ruta), "--embeddings", "simulado", "--salida", str(tmp_path), "--mlflow"]) == 0
    carpeta = next(tmp_path.glob("*_juez_prueba"))
    filas = [json.loads(x) for x in (carpeta / "veredictos.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [f["id"] for f in filas] == ["rd-21", "rd-34"] and filas[1]["abstencion"] == 1
    r = json.loads((carpeta / "resumen_juez.json").read_text(encoding="utf-8"))
    assert r["rag_cita_esperada"] == 1.0 and r["rag_juez_llamadas"] > 0


async def test_una_respuesta_que_falla_no_detiene_la_corrida():
    class Roto(JuezFalso):
        async def json(self, tipo, prompt):
            if tipo == "relevancia":
                raise TimeoutError("el juez no terminó")
            return await super().json(tipo, prompt)
    buena = _respuesta("Sí. Use el botón.\nFuente: Guía de uso, sección 12.7 X.")
    filas = await rj.calificar([buena, _respuesta("Sí.", corrida=2)], Roto(), Simulado())
    assert [f.get("error_juez") for f in filas] == ["TimeoutError", "TimeoutError"]
    assert rj.resumen(filas) == {} or "rag_fidelidad" not in rj.resumen(filas)



async def test_solo_reglas_no_llama_al_juez():
    """Sin juez validado (2-dic): la abstención, la cita y la latencia salen sin modelo."""
    juez = rj.JuezOllama(url="http://127.0.0.1:9")      # un puerto sin servidor: no debe llamarlo
    con = rj.Respuesta("rd3-01", 1, "p", "No, se guarda cifrada.\nFuente: Guía de uso, sección 10.2.", [], False, "ref", ["10.2"],
                       None, 1200.0, 0.002)
    sin = rj.Respuesta("rd3-31", 1, "p", "No tengo esa información.", [], True, None, [], None, 900.0, 0.002)
    filas = await rj.calificar([con, sin], juez, None, solo_reglas=True)
    assert juez.llamadas == 0 and not any(f.get("error_juez") for f in filas)
    assert filas[0]["cita_esperada"] == 1 and filas[1]["abstencion"] == 1 and "afirmaciones" not in filas[0]
    assert rj.resumen(filas)["rag_ms_p95"] == 1200.0
