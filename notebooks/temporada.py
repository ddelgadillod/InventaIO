"""
INV-81 — Funciones de la evaluación preregistrada de la temporada (`preregistro_temporada_2026.json`;
docs/INV-81-requerimientos.md), con pruebas sintéticas en `notebooks/tests/test_temporada.py`.

La lista de estacionales, la venta del año anterior (sin dato en un hueco de la bodega; la función de la exploración de
INV-63 daba 0), el crecimiento y el piso viven en `ml_service/prediccion/temporada.py`, porque los usa también el
servicio; aquí se reexportan. Propias de la evaluación: los factores del piso que se prueban y las reglas de selección,
de confirmación y del ajuste por estrato (tarea 7).
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ml_service"))
from prediccion.temporada import (  # noqa: E402,F401  (reexportadas para la evaluación)
    DESFASE_ANIO,
    DIAS_CRECIMIENTO,
    MIN_HABILES_AA,
    MIN_TEMPORADAS,
    MIN_UNIDADES,
    UMBRAL_ESTACIONAL,
    acumulada,
    aplicar_piso,
    crecimiento,
    estacionales,
    venta_anio_anterior,
)

ALPHA = 0.893
TOLERANCIA_COBERTURA = 0.05
MINIMO_FILAS_ESTRATO = 200
FACTORES_PISO = (0.5, 0.75, 1.0)


# ── Reglas ───────────────────────────────────────────
def regla_seleccion(comparaciones):
    """Elige entre V, F y VF según el preregistro. `comparaciones`: una fila por candidato con id, costo_est (costo de
    los estacionales), est_ic_bajo (mejora de ese costo frente a P0), resto_ic_alto (mejora del costo del resto) y
    cobertura (de la rama). Gana el de menor costo de los estacionales entre los que cumplen; si ninguno, P0."""
    t = pd.DataFrame(comparaciones).copy()
    t["cumple_estacionales"] = t["est_ic_bajo"] > 0
    t["cumple_resto"] = t["resto_ic_alto"] >= 0
    t["cumple_cobertura"] = (t["cobertura"] - ALPHA).abs() <= TOLERANCIA_COBERTURA
    t["elegible"] = t["cumple_estacionales"] & t["cumple_resto"] & t["cumple_cobertura"]
    elegibles = t[t["elegible"]]
    elegido = "P0" if elegibles.empty else str(elegibles.sort_values("costo_est").iloc[0]["id"])
    return elegido, t


def reglas_confirmacion(est_ic_bajo, resto_ic_alto, cobertura):
    """E1 a E3 de la confirmación."""
    e = {"E1": bool(est_ic_bajo > 0), "E2": bool(resto_ic_alto >= 0), "E3": bool(abs(cobertura - ALPHA) <= TOLERANCIA_COBERTURA)}
    return e, all(e.values())


def regla_ajuste_estratos(coberturas: dict, filas: dict, costo_ic_alto: float):
    """Tarea 7: entra si la cabeza queda en el margen, ningún otro estrato con al menos 200 filas sale de él y el costo
    de la rama no empeora. `coberturas` y `filas`: por estrato, con el ajuste nuevo."""
    dentro = {e: abs(c - ALPHA) <= TOLERANCIA_COBERTURA for e, c in coberturas.items()}
    cabeza = dentro.get("cabeza", False)
    otros = all(dentro[e] for e in coberturas if e != "cabeza" and filas.get(e, 0) >= MINIMO_FILAS_ESTRATO)
    d = {"cabeza_en_margen": bool(cabeza), "otros_en_margen": bool(otros), "costo_no_empeora": bool(costo_ic_alto >= 0)}
    return d, all(d.values())
