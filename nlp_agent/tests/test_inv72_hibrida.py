"""INV-72, búsqueda híbrida y evaluación del RAG (docs/INV-72-rag-hibrido.md). Sin red: los embeddings son los
simulados, que el CI puede calcular sin credenciales de AWS."""
import asyncio
import math

import pytest

from conocimiento import vectores as modulo_vectores
from conocimiento.bm25 import Indice
from conocimiento.embeddings import (
    Simulado,
    codificar,
    coseno,
    decodificar,
    texto_fragmento,
)
from conocimiento.hibrida import Hibrida, fusionar
from evaluacion import rag_estadistica as est
from evaluacion import rag_recuperacion as rec
from herramientas.catalogo import POR_NOMBRE

INDICE = Indice.desde_archivo()
SIMULADO = Simulado()
VECTORES = {f["id"]: SIMULADO.vector_sincrono(texto_fragmento(f)) for f in INDICE.fragmentos}


# --- Estadística (sección 6.6) ---

def test_wilson():
    p, lo, hi = est.wilson(3, 30)
    assert p == pytest.approx(0.1) and lo == pytest.approx(0.0346, abs=1e-3) and hi == pytest.approx(0.2562, abs=1e-3)
    assert est.wilson(30, 30)[2] == pytest.approx(1.0) and est.wilson(0, 30)[1] == pytest.approx(0.0)


def test_mcnemar_exacto():
    assert est.mcnemar_exacto(3, 0) == pytest.approx(0.25)
    assert est.mcnemar_exacto(5, 0) == pytest.approx(0.0625)
    assert est.mcnemar_exacto(0, 0) == 1.0 and est.mcnemar_exacto(4, 4) == 1.0


def test_auc_y_roc():
    assert est.auc([0.9, 0.8], [0.1, 0.2]) == 1.0
    assert est.auc([0.5], [0.5]) == 0.5
    puntos = est.roc([0.9, 0.6], [0.7])
    assert puntos[0]["sensibilidad"] == 0 and puntos[-1]["sensibilidad"] == 1 and puntos[-1]["falsos_positivos"] == 1


def test_bootstrap_determinista_y_pareado():
    valores = [0, 1, 1, 0, 1, 1, 1, 0, 1, 1]
    assert est.bootstrap(valores) == est.bootstrap(valores)
    m, lo, hi = est.bootstrap(valores)
    assert m == pytest.approx(0.7) and lo < m < hi
    d, lo, hi = est.bootstrap_pareado([1, 1, 1, 1], [0, 1, 0, 1])
    assert d == pytest.approx(0.5) and lo <= d <= hi
    with pytest.raises(ValueError):
        est.bootstrap_pareado([1], [1, 0])
    assert est.por_pregunta([[1, 0, 1], [0, 0, 0], []]) == pytest.approx([2 / 3, 0])


def test_kappa():
    assert est.kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert est.kappa([True, True, False, False], [True, False, True, False]) == pytest.approx(0.0)
    k, lo, hi = est.kappa_con_intervalo([True] * 20 + [False] * 20, [True] * 18 + [False] * 22, remuestreos=500)
    assert lo <= k <= hi and k == pytest.approx(0.9)


def test_umbral_youden_calibra_el_coseno_solo():
    """Sección 3.4: si los positivos ya los responde el BM25, la regla completa empata en cualquier τ alto; por eso
    se calibra la puerta del coseno sola, y el τ es el menor coseno de un positivo por encima de todos los negativos."""
    items = [(True, True, 0.80), (True, True, 0.60), (True, True, 0.40), (False, False, 0.50), (False, False, 0.30)]
    u = est.umbral_youden(items)
    assert u["umbral"] == 0.60 and u["falsos_positivos"] == 0 and u["sensibilidad"] == pytest.approx(2 / 3)
    assert u["regla_completa_sensibilidad"] == 1 and u["margen"] == pytest.approx(0.10)


# --- Embeddings y vectores (secciones 3.1 y 3.2) ---

def test_vectores_codificados_y_simulados():
    v = SIMULADO.vector_sincrono("¿Cómo descargo las compras en Excel?")
    assert len(v) == 1024 and math.isclose(sum(x * x for x in v), 1.0, rel_tol=1e-9)
    assert v == SIMULADO.vector_sincrono("¿Cómo descargo las compras en Excel?")
    assert decodificar(codificar(v)) == pytest.approx(v, abs=1e-6)
    assert coseno(v, v) == pytest.approx(1.0)


async def test_la_cache_no_repite_consultas():
    s = Simulado()
    await s.vector("pronóstico")
    await s.vector("pronóstico ")
    await s.vector("alertas")
    assert s.llamadas == 2


def test_vectores_desactualizados(tmp_path):
    datos = modulo_vectores.generar(Simulado())
    assert modulo_vectores.desactualizados(datos) == []
    primero = next(iter(datos["vectores"]))
    datos["vectores"][primero]["huella"] = "otra"
    datos["vectores"]["ya_no_existe"] = {"huella": "x", "v": ""}
    assert modulo_vectores.desactualizados(datos) == sorted([primero, "ya_no_existe"])


def test_los_vectores_versionados_corresponden_al_corpus():
    """Sección 3.2: si el corpus cambia y los vectores no se regeneran, el CI falla."""
    if not modulo_vectores.VECTORES.exists():
        pytest.skip("vectores.json todavía no se genera (se genera con Titan en local)")
    assert modulo_vectores.main(["comprobar"]) == 0


# --- La fusión y la búsqueda (secciones 3.3 a 3.5) ---

def test_fusion_por_rango_reciproco():
    r = fusionar(["a", "b", "c"], ["b", "c", "a"], k=60)
    assert [i for i, _ in r] == ["b", "a", "c"] or [i for i, _ in r] == ["b", "c", "a"]
    assert r[0] == ("b", pytest.approx(1 / 62 + 1 / 61))
    empate = fusionar(["y"], ["x"], k=60)
    assert [i for i, _ in empate] == ["x", "y"]                 # a igual puntaje, el id menor


async def test_hibrida_se_abstiene_y_responde():
    h = Hibrida(INDICE, VECTORES, Simulado(), umbral=0.99)
    b = await h.buscar("¿Va a llover mañana?")
    assert b.encontrados == [] and b.modo == "hibrida" and not b.pasa_bm25 and not b.pasa_coseno
    b = await h.buscar("¿Qué significa el semáforo de inventario?")
    assert b.pasa_bm25 and len(b.encontrados) == 3 and b.fusion[0][1] >= b.fusion[1][1]


async def test_si_bedrock_falla_queda_el_bm25():
    class Roto(Simulado):
        async def _calcular(self, texto):
            raise TimeoutError("sin red")
    h = Hibrida(INDICE, VECTORES, Roto(), umbral=0.5)
    consulta = "¿Cómo se calcula la cantidad que se recomienda comprar?"
    b = await h.buscar(consulta)
    assert b.modo == "bm25" and b.error == "TimeoutError"
    assert [e.fragmento["id"] for e in b.encontrados] == [e.fragmento["id"] for e in INDICE.responde(consulta)]


async def test_el_tiempo_estimado_dentro_de_aws():
    """La guarda de latencia: el cómputo local más la latencia que reporta Bedrock, sin la red; de la caché, 0."""
    class ConLatencia(Simulado):
        def __init__(self):
            super().__init__()
            self.ms_bedrock = {}

        async def _calcular(self, texto):
            await asyncio.sleep(0.05)                 # la red local
            self.ms_bedrock[texto] = 100.0
            return self.vector_sincrono(texto)
    h = Hibrida(INDICE, VECTORES, ConLatencia(), umbral=0.5)
    b = await h.buscar("¿Qué significa el semáforo de inventario?")
    assert b.ms_embedding >= 50 and b.ms_aws == pytest.approx(b.ms - b.ms_embedding + 100.0)
    otra = await h.buscar("¿Qué significa el semáforo de inventario?")       # de la caché
    assert otra.ms_aws == pytest.approx(otra.ms - otra.ms_embedding)


async def test_sin_umbral_calibrado_no_corre():
    with pytest.raises(RuntimeError, match="sin calibrar"):
        await Hibrida(INDICE, VECTORES, Simulado(), umbral=None).buscar("semáforo")


# --- La herramienta: sin la mejora, idéntica; con ella, dice el modo (sección 3.6) ---

class _Ctx:
    def __init__(self, hibrida: bool):
        self.pregunta, self._h = None, hibrida

    def activa(self, nombre):
        return self._h and nombre == "hibrida"


async def test_la_herramienta_con_y_sin_la_mejora(monkeypatch):
    glosario = POR_NOMBRE["buscar_en_glosario"]
    p = glosario.validar({"consulta": "¿Qué significa el semáforo de inventario?"})
    sin = (await glosario.ejecutar(_Ctx(False), p)).para_modelo
    assert "busqueda" not in sin
    monkeypatch.setattr(type(glosario), "_hibrida", Hibrida(INDICE, VECTORES, Simulado(), umbral=0.5))
    con = (await glosario.ejecutar(_Ctx(True), p)).para_modelo
    assert con["busqueda"] == "hibrida" and con["resultado"] == "encontrado"


# --- La evaluación de la recuperación (secciones 6.1 y 3.4) ---

def test_metricas_de_una_pregunta():
    it = rec.Item("x", "q", False, frozenset({"12.7"}))
    frags = [{"id": "a", "seccion": "Parte II · 12.6 Predicciones"}, {"id": "b", "seccion": "Parte II · 12.7 Recomendaciones"},
             {"id": "c", "seccion": "Parte II · 12.7 Recomendaciones"}]
    m = rec.medir(it, frags, n_relevantes=2)
    assert (m["hit_1"], m["hit_3"], m["rr"], m["precision_3"]) == (0, 1, 0.5, pytest.approx(2 / 3))
    ideal = 1 + 1 / math.log2(3)
    assert m["ndcg_3"] == pytest.approx((1 / math.log2(3) + 1 / math.log2(4)) / ideal)
    assert rec.medir(it, [], 2)["hit_5"] == 0


def test_la_calibracion_no_usa_los_conjuntos_de_decision_ni_de_aceptacion():
    from herramientas.contexto import normal
    usados = rec.items_calibracion()
    assert {c for c, _ in usados} <= {"glosario", "guia-dev", "abstencion-dev"}
    prohibidas = {normal(it.texto) for c in rec.NO_CALIBRAR_CON for it in rec.items(c)}
    assert not {normal(it.texto) for _, it in usados} & prohibidas
    assert sum(it.sin_respuesta for _, it in usados) == 15 and sum(not it.sin_respuesta for _, it in usados) == 75


async def test_evaluar_y_resumir_el_glosario_con_bm25():
    """El criterio 3 visto por la evaluación: el glosario en hit@3 = 1,0 y las consultas «fuera», sin respuesta."""
    filas = await rec.evaluar("bm25", "glosario", INDICE, None)
    r = rec.resumen(filas)
    assert r["hit_3"] == 1.0 and r["abstencion"] == 1.0 and r["preguntas_con_respuesta"] == 60
    assert r["hit_3_ic_inf"] < 1.0 and 0 <= r["mrr_ic_inf"] <= r["mrr"] <= r["mrr_ic_sup"] <= 1


class _ClienteFalso:
    def __init__(self):
        self.runs = []

    def experimento(self, nombre, descripcion=None):
        return nombre

    def crear_run(self, experimento, nombre, inicio, params, metricas, tags):
        self.runs.append({"experimento": experimento, "nombre": nombre, "params": params, "metricas": metricas, "tags": tags,
                          "archivos": [], "datasets": []})
        return str(len(self.runs))

    def dataset(self, run_id, nombre, huella, url):
        self.runs[int(run_id) - 1]["datasets"].append((nombre, huella))

    def subir(self, run_id, ruta):
        self.runs[int(run_id) - 1]["archivos"].append(ruta.name)

    def terminar(self, run_id, fin):
        pass


def test_la_medicion_y_la_calibracion_quedan_en_mlflow(tmp_path, monkeypatch):
    """Sección 9.1, con embeddings simulados y un cliente de MLflow falso."""
    cliente = _ClienteFalso()
    monkeypatch.setattr("evaluacion.registro_mlflow.ClienteMlflow", lambda uri: cliente)
    assert rec.main(["medir", "--sistema", "hibrida", "--proveedor", "simulado", "--umbral", "0.5", "--conjunto", "guia-dev",
                     "--salida", str(tmp_path), "--mlflow"]) == 0
    assert rec.main(["calibrar", "--proveedor", "simulado", "--salida", str(tmp_path), "--mlflow"]) == 0
    medida, calibracion = cliente.runs
    assert medida["experimento"] == "rag-recuperacion" and medida["nombre"] == "hibrida · guia-dev"
    assert {"hit_3", "hit_3_ic_inf", "hit_3_ic_sup", "mrr", "ndcg_3", "busqueda_ms_p95"} <= set(medida["metricas"])
    assert medida["params"]["umbral_coseno"] == "0.5" and medida["params"]["k_rrf"] == "60" and len(medida["params"]["preregistro"]) == 12
    assert medida["datasets"][0][0] == "guia-dev" and len(medida["archivos"]) == 2
    assert all(isinstance(v, float) and not math.isnan(v) for v in medida["metricas"].values())
    assert 0 < calibracion["metricas"]["umbral_coseno"] <= 1 and calibracion["tags"]["historia"] == "INV-72"


# --- Enmienda 1, segunda ronda: el peso del BM25 y la cobertura sin coseno ---

def test_fusion_con_pesos():
    r = fusionar(["a", "b"], ["b", "a"], k=60, pesos=(2.0, 1.0))
    assert [i for i, _ in r] == ["a", "b"] and r[0][1] == pytest.approx(2 / 61 + 1 / 62)
    assert fusionar(["a"], ["b"], k=60) == fusionar(["a"], ["b"], k=60, pesos=(1.0, 1.0))


async def test_sin_el_coseno_el_bm25_necesita_mas_cobertura():
    """Una pregunta que el BM25 deja pasar con poca cobertura se calla si el coseno no confirma; con la cobertura de
    siempre (0,5) pasaría."""
    consulta = "como le subo una foto a un producto?"
    assert INDICE.responde(consulta)                                        # el BM25 solo la deja pasar
    cobertura = INDICE.cobertura(consulta, INDICE.buscar(consulta, 1)[0].fragmento["id"])
    assert 0.5 <= cobertura < 0.65
    estricta = Hibrida(INDICE, VECTORES, Simulado(), umbral=0.99)
    laxa = Hibrida(INDICE, VECTORES, Simulado(), umbral=0.99, cobertura_sin_coseno=0.5)
    assert (await estricta.buscar(consulta)).encontrados == [] and (await laxa.buscar(consulta)).encontrados


async def test_la_calibracion_de_la_segunda_ronda_con_simulados():
    h = Hibrida(INDICE, VECTORES, Simulado(), umbral=0.5)
    r = await rec.calibrar_ronda2(h)
    assert len(r["rejilla"]) == len(rec.PESOS_BM25) * len(rec.COBERTURAS) and r["n_negativos"] == 25
    assert all(x["hit3_glosario"] <= 60 for x in r["rejilla"])


# --- Tercera ronda (enmienda 2): el reordenamiento con Qwen ---

from conocimiento import reordenar as ro  # noqa: E402
from llm.cliente import RespuestaLLM  # noqa: E402


class _LLM:
    def __init__(self, texto=None, error=None):
        self.texto, self.error, self.prompts = texto, error, []

    async def chat(self, mensajes, herramientas=None, opciones=None):
        self.prompts.append(mensajes[-1]["content"])
        if self.error:
            raise self.error
        return RespuestaLLM(self.texto)


def test_leer_la_eleccion_del_modelo():
    assert ro.leer_eleccion('<think>x</think>```json\n{"fragmentos": [3, 1, 3, 9, 2]}\n```', 5) == [3, 1, 2]
    assert ro.leer_eleccion('{"fragmentos": []}', 5) == []
    with pytest.raises(ValueError):
        ro.leer_eleccion("no sé", 5)


async def test_el_reordenador_elige_completa_y_se_abstiene():
    h = Hibrida(INDICE, VECTORES, Simulado(), umbral=0.5)
    llm = _LLM('{"fragmentos": [2]}')
    r = await ro.Reordenador(h, llm).buscar("¿Cómo descargo las compras en Excel?", "exportar compras")
    assert r.modo == "reordenada" and len(r.encontrados) == 3 and r.encontrados[0].fragmento["id"] == r.candidatos[1]
    assert len(r.candidatos) <= ro.MAX_CANDIDATOS and "[1] (" in llm.prompts[0]
    vacio = await ro.Reordenador(h, _LLM('{"fragmentos": []}')).buscar("¿Va a llover mañana?")
    assert vacio.encontrados == [] and vacio.modo == "reordenada"


async def test_si_el_modelo_falla_queda_la_hibrida():
    h = Hibrida(INDICE, VECTORES, Simulado(), umbral=0.5)
    r = await ro.Reordenador(h, _LLM(error=TimeoutError())).buscar("¿Qué significa el semáforo de inventario?")
    assert r.modo == "hibrida" and r.error == "TimeoutError" and r.encontrados == (await h.buscar(
        "¿Qué significa el semáforo de inventario?")).encontrados


async def test_la_herramienta_con_la_mejora_reordenar(monkeypatch):
    glosario = POR_NOMBRE["buscar_en_glosario"]
    h = Hibrida(INDICE, VECTORES, Simulado(), umbral=0.5)
    monkeypatch.setattr(type(glosario), "_reordenador", ro.Reordenador(h, _LLM('{"fragmentos": [1]}')))

    class Ctx:
        pregunta = "¿Qué significa el semáforo de inventario?"

        def activa(self, nombre):
            return nombre == "reordenar"
    r = (await glosario.ejecutar(Ctx(), glosario.validar({"consulta": "semáforo"}))).para_modelo
    assert r["busqueda"] == "reordenada" and r["resultado"] == "encontrado" and r["total"] == 3
