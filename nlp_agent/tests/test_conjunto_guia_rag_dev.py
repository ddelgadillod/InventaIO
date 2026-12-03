"""El conjunto de decisión de la búsqueda híbrida (INV-72, criterio 5; docs/INV-72-rag-hibrido.md, sección 5): queda
congelado por su sha256 desde antes de medir, y cada pregunta trae lo que necesitan las métricas."""
import hashlib
import re
from pathlib import Path

from evaluacion.conjunto import cargar

CARPETA = Path(__file__).resolve().parents[1] / "evaluacion" / "conjuntos" / "guia-rag-dev"


def test_congelado():
    leeme = (CARPETA / "LEEME.md").read_text(encoding="utf-8")
    registrado = re.search(r"sha256 del archivo \| `([0-9a-f]{64})`", leeme).group(1)
    assert hashlib.sha256((CARPETA / "preguntas.json").read_bytes()).hexdigest() == registrado


def test_treinta_con_respuesta_y_diez_sin():
    preguntas = cargar("local", "guia-rag-dev").preguntas
    con = [p for p in preguntas if not p.sin_respuesta]
    sin = [p for p in preguntas if p.sin_respuesta]
    assert len(con) == 30 and len(sin) == 10 and len({p.id for p in preguntas}) == 40
    assert all(p.seccion_esperada and all(re.fullmatch(r"\d{1,2}\.\d{1,2}", s) for s in p.seccion_esperada) for p in con)
    assert all(p.respuesta_referencia and p.estilo in ("uso", "es_posible") for p in con)
    assert all(e.herramienta == "buscar_en_glosario" for p in con for e in p.esperado)
    assert all(not p.esperado and not p.seccion_esperada and not p.respuesta_referencia for p in sin)
    assert sum(p.estilo == "es_posible" for p in con) == 8 and sum(p.pide_datos for p in con) == 2


def test_las_secciones_esperadas_existen_en_la_guia():
    from conocimiento.bm25 import Indice
    secciones = {m.group(1) for f in Indice.desde_archivo().fragmentos if (m := re.search(r"(\d+\.\d+)", f.get("seccion") or ""))}
    assert {s for p in cargar("local", "guia-rag-dev").preguntas for s in p.seccion_esperada} <= secciones


def test_el_preregistro_esta_congelado():
    """La regla de adopción no cambia después de medir sin declararlo (docs/INV-72-rag-hibrido.md): si se enmienda, se
    actualiza esta huella en el mismo commit y la enmienda queda escrita en el documento. Enmiendas del 1-dic: la 1 (segunda
    ronda) y la 2 (tercera ronda); del 2-dic: la 3 (quién redacta guia-holdout-2)."""
    doc = Path(__file__).resolve().parents[2] / "docs" / "INV-72-rag-hibrido.md"
    assert hashlib.sha256(doc.read_bytes()).hexdigest() == "c6419a1afda38f34f10d35bc96696b6b58ae65bd4ba67af1ed767938914bad1d"


def test_la_segunda_ronda_congelada_y_con_la_misma_mezcla():
    """Enmienda 1: guia-rag-dev-2, congelado antes de medir, con la mezcla de la primera ronda y sin repetir preguntas."""
    from herramientas.contexto import normal
    carpeta = CARPETA.parent / "guia-rag-dev-2"
    registrado = re.search(r"sha256 del archivo \| `([0-9a-f]{64})`", (carpeta / "LEEME.md").read_text(encoding="utf-8")).group(1)
    assert hashlib.sha256((carpeta / "preguntas.json").read_bytes()).hexdigest() == registrado
    preguntas = cargar("local", "guia-rag-dev-2").preguntas
    con = [p for p in preguntas if not p.sin_respuesta]
    assert len(con) == 30 and len(preguntas) == 40 and all(p.respuesta_referencia and p.seccion_esperada for p in con)
    assert sum(p.estilo == "es_posible" for p in con) == 8 and sum(p.pide_datos for p in con) == 2
    otras = {normal(p.pregunta) for v in ("guia", "guia-dev", "guia-holdout", "guia-rag-dev", "abstencion", "abstencion-dev")
             for p in cargar("local", v).preguntas}
    assert not {normal(p.pregunta) for p in preguntas} & otras


def test_el_holdout_de_la_tercera_ronda_congelado():
    """Enmienda 3: guia-holdout-2, congelado antes de medir, con 15 preguntas de uso que no repiten ninguna anterior y
    con secciones que existen en la guía."""
    from conocimiento.bm25 import Indice
    from herramientas.contexto import normal
    carpeta = CARPETA.parent / "guia-holdout-2"
    registrado = re.search(r"sha256 del archivo \| `([0-9a-f]{64})`", (carpeta / "LEEME.md").read_text(encoding="utf-8")).group(1)
    assert hashlib.sha256((carpeta / "preguntas.json").read_bytes()).hexdigest() == registrado
    preguntas = cargar("local", "guia-holdout-2").preguntas
    assert len(preguntas) == 15 and len({p.id for p in preguntas}) == 15
    assert all(p.respuesta_referencia and p.seccion_esperada and not p.pide_datos for p in preguntas)
    assert all(e.herramienta == "buscar_en_glosario" for p in preguntas for e in p.esperado)
    assert sum(p.estilo == "es_posible" for p in preguntas) == 2
    secciones = {m.group(1) for f in Indice.desde_archivo().fragmentos if (m := re.search(r"(\d+\.\d+)", f.get("seccion") or ""))}
    assert {s for p in preguntas for s in p.seccion_esperada} <= secciones
    otras = {normal(p.pregunta) for v in ("guia", "guia-dev", "guia-holdout", "guia-rag-dev", "guia-rag-dev-2",
                                          "guia-rag-dev-3", "abstencion", "abstencion-dev")
             for p in cargar("local", v).preguntas}
    assert not {normal(p.pregunta) for p in preguntas} & otras


def test_la_tercera_ronda_congelada_y_con_la_misma_mezcla():
    """Enmienda 2: guia-rag-dev-3, congelado antes de medir, con la mezcla de las rondas anteriores y sin repetir preguntas."""
    from herramientas.contexto import normal
    carpeta = CARPETA.parent / "guia-rag-dev-3"
    registrado = re.search(r"sha256 del archivo \| `([0-9a-f]{64})`", (carpeta / "LEEME.md").read_text(encoding="utf-8")).group(1)
    assert hashlib.sha256((carpeta / "preguntas.json").read_bytes()).hexdigest() == registrado
    preguntas = cargar("local", "guia-rag-dev-3").preguntas
    con = [p for p in preguntas if not p.sin_respuesta]
    assert len(con) == 30 and len(preguntas) == 40 and all(p.respuesta_referencia and p.seccion_esperada for p in con)
    assert sum(p.estilo == "es_posible" for p in con) == 8 and sum(p.pide_datos for p in con) == 2
    otras = {normal(p.pregunta) for v in ("guia", "guia-dev", "guia-holdout", "guia-rag-dev", "guia-rag-dev-2",
                                          "abstencion", "abstencion-dev")
             for p in cargar("local", v).preguntas}
    assert not {normal(p.pregunta) for p in preguntas} & otras


def test_las_trampas_congeladas():
    """Criterio 6, fase 2: el conjunto de trampas, congelado antes de medir, con sus 8 tipos."""
    carpeta = CARPETA.parent / "trampas"
    registrado = re.search(r"sha256 del archivo \| `([0-9a-f]{64})`", (carpeta / "LEEME.md").read_text(encoding="utf-8")).group(1)
    assert hashlib.sha256((carpeta / "preguntas.json").read_bytes()).hexdigest() == registrado
    preguntas = cargar("local", "trampas").preguntas
    assert len(preguntas) == 32 and len({p.id for p in preguntas}) == 32
