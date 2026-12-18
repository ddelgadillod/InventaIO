"""INV-80 — Pruebas sintéticas de la evaluación de los horizontes de 7 y 30 días: la rejilla de la receta, la base del modelo
relativo por horizonte, la referencia de hoy (reparto y ventanas encadenadas) y sus columnas."""
import importlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import exploracion_2026 as ex  # noqa: E402
import reentrenar_nivel1 as receta  # noqa: E402
import temporada as tp  # noqa: E402
from exportar_modelos_nivel1_v2 import entrenar_baseline  # noqa: E402

from prediccion.features import Calendario, factor_calendario  # noqa: E402

hz = importlib.import_module("22_horizontes")
expl = importlib.import_module("17_exploracion_2026")
FEATS = ["nivel_medio_60d", "factor_calendario_ventana", "venta_aa_rel"]


class Constante:
    """Un modelo que predice siempre `valor` y guarda las filas que recibió."""

    def __init__(self, valor):
        self.valor, self.vistas = valor, []

    def predict(self, x):
        self.vistas.append(x.copy())
        return np.full(len(x), self.valor)


def modelo(horizonte, q50=1.0, qneg=2.0):
    return dict(tipo="lgb", feats=FEATS, m50=Constante(q50), mneg=Constante(qneg), offsets={}, offset_global=0.0, horizonte=horizonte)


def filas(n=3, nivel=2.0):
    return pd.DataFrame({"nivel_medio_60d": [nivel] * n, "estrato": ["cola"] * n, "factor_calendario_ventana": 1.0,
                         "venta_aa_rel": 0.5, "factor_15": 1.1, "venta_aa_15": 31.0, "factor_w2": 0.9, "venta_aa_w2": 62.0})


# ── La rejilla ───────────────────────────────────────
def test_con_15_dias_la_rejilla_es_la_de_siempre():
    habiles = pd.date_range("2022-01-01", periods=1700, freq="D")
    ancla = habiles[len(habiles) - 1 - 15]
    assert np.array_equal(receta.rejilla_horizonte(habiles, 15), ex.rejilla(habiles, ancla=ancla, hasta=ancla))


def test_cada_horizonte_termina_en_su_ultimo_origen_con_ventana_completa_y_va_cada_15():
    habiles = pd.date_range("2022-01-01", periods=1700, freq="D")
    for h in (7, 15, 30):
        idx = receta.rejilla_horizonte(habiles, h)
        assert idx[-1] == len(habiles) - 1 - h
        assert set(np.diff(idx)) == {15} and idx[0] < 15


# ── La base del modelo por horizonte ─────────────────
def test_la_base_usa_el_horizonte_del_modelo():
    d = filas(nivel=2.0)
    assert np.allclose(expl.base_de(d, 7), 2.0 * 7 + 1) and np.allclose(expl.base_de(d), 2.0 * 15 + 1)
    p50, pneg = expl.predecir(modelo(30), d)
    assert np.allclose(p50, 2.0 * 30 + 1) and np.allclose(pneg, 2 * (2.0 * 30 + 1))


def test_un_modelo_sin_horizonte_es_de_15():
    m = modelo(15)
    del m["horizonte"]
    assert np.allclose(expl.predecir(m, filas(nivel=1.0))[0], 16.0)


def test_la_base_de_las_ramas_suaves_usa_el_horizonte():
    d = pd.DataFrame({"nivel_medio_60d": [1.0] * 4, receta.TARGET: [8.0] * 4, "codigo_item": ["A"] * 4, "sucursal": ["P"] * 4})
    p = entrenar_baseline(d, "suave_no_perecedero", {("A", "P"): "cola"}, horizonte=7)
    assert p["horizonte"] == 7 and np.isclose(p["razon_cuantil_global"], 8.0 / (7 + 1))


# ── La referencia de hoy ─────────────────────────────
def test_reparto_de_7_dias():
    m15 = modelo(15)
    d = filas(nivel=2.0)
    p50, pneg = hz.referencia(m15, d, 7)
    base15 = 2.0 * 15 + 1
    assert np.allclose(p50, base15 * 7 / 15) and np.allclose(pneg, 2 * base15 * 7 / 15)
    vista = m15["m50"].vistas[0]
    assert np.allclose(vista["factor_calendario_ventana"], 1.1) and np.allclose(vista["venta_aa_rel"], 31.0 / base15)


def test_ventanas_encadenadas_de_30_dias():
    m15 = modelo(15)
    p50, pneg = hz.referencia(m15, filas(nivel=2.0), 30)
    base15 = 2.0 * 15 + 1
    assert np.allclose(p50, 2 * base15) and np.allclose(pneg, 4 * base15)
    primera, segunda = m15["m50"].vistas
    assert np.allclose(primera["factor_calendario_ventana"], 1.1) and np.allclose(segunda["factor_calendario_ventana"], 0.9)
    assert np.allclose(segunda["venta_aa_rel"], 62.0 / base15)


def test_columnas_de_la_referencia_miden_las_ventanas_de_15():
    habiles = pd.date_range("2024-01-01", "2025-12-31", freq="D")
    marcas = pd.DataFrame({"es_cierre_programado": False, "es_quincena": habiles.day == 15}, index=habiles)
    cal = Calendario(habiles=habiles, marcas=marcas)
    pares = ["A|P", "B|P"]
    x = np.ones((len(habiles), 2)) * np.array([1.0, 2.0])
    contexto = dict(calendario=cal, habiles=habiles, pares=pares, acum_aa=tp.acumulada(x),
                    parametros={"eventos_calendario": [{"columna": "es_quincena", "operador": "verdadero", "factor": 2.0}]})
    origen = pd.Timestamp("2025-06-01")
    f = pd.DataFrame({"par": pares, "fecha_origen": origen})
    out = hz.columnas_referencia(f, contexto, 30)
    p15 = {**contexto["parametros"], "horizonte": 15}
    dias = cal.proximos_habiles(origen, 30)
    assert np.isclose(out["factor_15"].iloc[0], factor_calendario(cal, origen, p15))
    assert np.isclose(out["factor_w2"].iloc[0], factor_calendario(cal, dias[14], p15))
    assert np.allclose(out["venta_aa_15"], [15.0, 30.0]) and np.allclose(out["venta_aa_w2"], [15.0, 30.0])
    assert "factor_w2" not in hz.columnas_referencia(f, contexto, 7).columns


# ── El reentrenamiento programado de los tres horizontes ──
class Args:
    dw = repo = Path("/tmp")
    exportar_sin_regla = False
    base = "origin/develop"


def test_el_reentrenamiento_junta_los_horizontes_y_exporta_solo_los_que_pasan(monkeypatch, tmp_path):
    monkeypatch.setenv("REENTRENAMIENTO_CACHE", str(tmp_path))
    ops = receta.Operaciones(Args())
    monkeypatch.setattr(ops, "horizontes_extra", lambda: [7, 30])
    monkeypatch.setattr(ops, "_evaluar_horizonte", lambda h: {"cumple": h == 7, "mejora_costo": 0.01 * h})
    e = ops.evaluar()
    assert e["cumple"] and not e["cumple_15"] and e["mejora_costo"] == 0.15 and set(e["horizontes"]) == {7, 30}
    assert [h for h, _ in receta.horizontes_a_exportar(e)] == [7]
    assert [h for h, _ in receta.horizontes_a_exportar({"cumple": True})] == [15]


def test_sin_paquetes_extra_solo_se_reentrena_el_de_15(tmp_path, monkeypatch):
    monkeypatch.setenv("REENTRENAMIENTO_CACHE", str(tmp_path))
    (tmp_path / "models").mkdir()
    args = Args()
    args.repo = tmp_path
    assert receta.Operaciones(args).horizontes_extra() == []
    (tmp_path / "models" / "nivel1_h30_intermitente.joblib").write_bytes(b"")
    assert receta.Operaciones(args).horizontes_extra() == [30]
