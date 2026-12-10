"""Confirmación de la guía de INV-72 (criterio 1): el conjunto queda congelado por su sha256 desde antes de medir, y
cada pregunta tiene su sección esperada. Escritas con ayuda del agente (LEEME.md)."""
import hashlib
import re
from pathlib import Path

from evaluacion.conjunto import cargar

CARPETA = Path(__file__).resolve().parents[1] / "evaluacion" / "conjuntos" / "guia-holdout"


def test_congelado():
    leeme = (CARPETA / "LEEME.md").read_text(encoding="utf-8")
    registrado = re.search(r"sha256 del archivo \| `([0-9a-f]{64})`", leeme).group(1)
    assert hashlib.sha256((CARPETA / "preguntas.json").read_bytes()).hexdigest() == registrado


def test_quince_preguntas_de_la_guia_con_su_seccion():
    preguntas = cargar("local", "guia-holdout").preguntas
    assert len(preguntas) == 15 and len({p.id for p in preguntas}) == 15
    assert all(p.seccion_esperada and all(re.fullmatch(r"\d{1,2}\.\d{1,2}", s) for s in p.seccion_esperada) for p in preguntas)
    assert {p.rol for p in preguntas} == {"gerente", "admin_sucursal", "admin_bodega"}
    assert all(e.herramienta == "buscar_en_glosario" for p in preguntas for e in p.esperado)
