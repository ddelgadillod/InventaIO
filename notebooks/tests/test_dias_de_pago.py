"""INV-75 — Pruebas sintéticas de `dias_de_pago.py`: las marcas de los días de pago, las variables del candidato B,
la estimación de los tramos del candidato A y la regla de selección con la condición del último periodo."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dias_de_pago as dp  # noqa: E402


def calendario(desde, hasta, festivos=()):
    """dim_tiempo mínima indexada por fecha, con el día ISO de la semana y los festivos dados."""
    fechas = pd.date_range(desde, hasta, freq="D")
    fest = pd.DatetimeIndex(pd.to_datetime(list(festivos)))
    return pd.DataFrame({
        "dia_semana": fechas.day_of_week + 1, "dia": fechas.day, "es_festivo": fechas.isin(fest),
        "es_puente_festivo": False, "es_semana_santa": False,
        "es_periodo_prima": ((fechas.month == 6) & (fechas.day >= 10)) | ((fechas.month == 12) & (fechas.day <= 20)),
        "bloque_diciembre": "ninguno",
    }, index=fechas)


# ── Días de pago ─────────────────────────────────────
def test_dia_de_pago_en_dia_bancario():
    pago = dp.dias_de_pago(calendario("2026-04-01", "2026-04-30"))
    assert list(pago[pago].index.strftime("%Y-%m-%d")) == ["2026-04-15", "2026-04-30"]   # miércoles y jueves


def test_dia_de_pago_en_fin_de_semana_pasa_al_viernes():
    # 15-mar-2026 es domingo y 31-may-2026 es domingo
    pago = dp.dias_de_pago(calendario("2026-03-01", "2026-05-31"))
    fechas = list(pago[pago].index.strftime("%Y-%m-%d"))
    assert "2026-03-13" in fechas and "2026-03-15" not in fechas
    assert "2026-05-29" in fechas and "2026-05-31" not in fechas


def test_dia_de_pago_en_festivo_pasa_al_habil_anterior():
    # 15-jun-2026 es lunes festivo (Sagrado Corazón): el pago queda el viernes 12
    pago = dp.dias_de_pago(calendario("2026-06-01", "2026-06-30", festivos=["2026-06-15"]))
    fechas = list(pago[pago].index.strftime("%Y-%m-%d"))
    assert "2026-06-12" in fechas and "2026-06-15" not in fechas


def test_un_dia_de_pago_por_quincena():
    pago = dp.dias_de_pago(calendario("2025-01-01", "2025-12-31"))
    assert int(pago.sum()) == 24


# ── Variables de B ───────────────────────────────────
def test_variables_b_cuentan_solo_los_dias_de_la_ventana():
    marcas = calendario("2026-01-20", "2026-02-28")
    pago = dp.marcas_de_pago(marcas)
    ventana = pd.bdate_range("2026-01-26", periods=15)          # 26-ene a 13-feb
    v = dp.variables_b(pago, ventana)
    primera = sum(1 for d in ventana if d.day <= 7)
    assert v["frac_primera_semana"] == pytest.approx(primera / 15)
    assert v["frac_dias_pago"] == pytest.approx(2 / 15)           # el 30-ene (el 31 es sábado) y el 13-feb (el 15 es domingo)
    assert v["frac_prima"] == 0


def test_variables_b_ventana_sin_inicio_de_mes():
    pago = dp.marcas_de_pago(calendario("2026-04-01", "2026-05-31"))
    v = dp.variables_b(pago, pd.bdate_range("2026-04-09", periods=15))   # 9 a 29 de abril
    assert v["frac_primera_semana"] == 0 and v["frac_dias_pago"] == pytest.approx(1 / 15)


def test_variables_b_prima_de_junio():
    pago = dp.marcas_de_pago(calendario("2026-06-01", "2026-07-31"))
    ventana = pd.bdate_range("2026-06-16", periods=15)
    v = dp.variables_b(pago, ventana)
    assert v["frac_prima"] == pytest.approx(sum(1 for d in ventana if d.month == 6) / 15)


def test_variables_b_sin_fuga_dependen_solo_de_la_ventana():
    """Cambiar el calendario después de la ventana no cambia las variables."""
    marcas = calendario("2026-01-01", "2026-03-31")
    ventana = pd.bdate_range("2026-01-05", periods=15)
    antes = dp.variables_b(dp.marcas_de_pago(marcas), ventana)
    otro = marcas.copy()
    otro.loc["2026-02-15":, "es_periodo_prima"] = True
    assert dp.variables_b(dp.marcas_de_pago(otro), ventana) == antes


# ── Tramos de A ──────────────────────────────────────
def serie_sintetica(efecto_primera_semana=1.4, efecto_quincena=1.0, ruido=0.05, semilla=0):
    fechas = pd.bdate_range("2022-01-03", "2024-12-31")
    rng = np.random.default_rng(semilla)
    dia, mes = fechas.day, fechas.month
    ordinario = np.isin(mes, dp.MESES_ORDINARIOS)
    log_v = 10 + 0.0002 * np.arange(len(fechas)) + rng.normal(0, ruido, len(fechas))
    log_v += np.where((dia <= 7) & ordinario, np.log(efecto_primera_semana), 0)
    log_v += np.where((dia >= 15) & (dia <= 17) & ordinario, np.log(efecto_quincena), 0)
    return pd.Series(np.exp(log_v), index=fechas), calendario("2021-12-01", "2025-01-31")


def test_estimar_tramos_recupera_el_efecto_y_deja_fuera_lo_que_no_hay():
    venta, marcas = serie_sintetica()
    t = dp.estimar_tramos(venta, marcas).set_index("tramo")
    assert t.loc["Primera semana (1-7)", "factor"] == pytest.approx(1.4, rel=0.02)
    assert t.loc["Primera semana (1-7)", "incluido"]
    assert t.loc["Primera semana (1-7)", "ic_bajo"] < 1.4 < t.loc["Primera semana (1-7)", "ic_alto"]
    assert not t.loc["Quincena (15-17)", "incluido"]                # sin efecto: el intervalo cruza 1
    assert t.loc["Quincena (15-17)", "ic_bajo"] < 1 < t.loc["Quincena (15-17)", "ic_alto"]


def test_mco_igual_a_la_solucion_cerrada():
    rng = np.random.default_rng(1)
    X = np.column_stack([np.ones(200), rng.normal(size=200)])
    y = 2 + 3 * X[:, 1] + rng.normal(0, 0.1, 200)
    beta, ee, gl = dp.mco(y, X)
    assert beta == pytest.approx(np.linalg.solve(X.T @ X, X.T @ y))
    assert gl == 198 and (ee > 0).all()


def test_eventos_a_reemplaza_los_tramos_de_siempre():
    vigentes = [{"evento": "Festivo", "factor": 0.884, "columna": "es_festivo", "operador": "verdadero"},
                {"evento": "Inicio de mes (1-3)", "factor": 1.284, "columna": "dia", "operador": "<=", "valor": 3},
                {"evento": "Quincena (15-17)", "factor": 0.893, "columna": "es_quincena", "operador": "verdadero"},
                {"evento": "Fin de mes (>=28)", "factor": 0.93, "columna": "dia", "operador": ">=", "valor": 28}]
    tramos = pd.DataFrame([dict(tramo="Primera semana (1-7)", dia_desde=1, dia_hasta=7, factor=1.41, incluido=True),
                           dict(tramo="Quincena (15-17)", dia_desde=15, dia_hasta=17, factor=0.99, incluido=False)])
    eventos = dp.eventos_a(vigentes, tramos)
    assert [e["evento"] for e in eventos] == ["Festivo", "Primera semana (1-7)"]
    nuevo = eventos[1]
    assert nuevo["operador"] == "entre" and nuevo["valor"] == [1, 7] and nuevo["meses"] == list(range(2, 12))


# ── Regla de selección ───────────────────────────────
def fila(cid, costo, ic_bajo=0.01, wape_ic_alto=0.01, cobertura=0.893, f3=0.01):
    return dict(id=cid, costo=costo, costo_ic_bajo=ic_bajo, wape_ic_alto=wape_ic_alto, cobertura=cobertura,
                mejora_costo_F3=f3)


def test_seleccion_elige_el_de_menor_costo_entre_los_que_cumplen():
    assert dp.regla_seleccion([fila("A", 100), fila("B", 90)])[0] == "B"


@pytest.mark.parametrize("cambio", [dict(ic_bajo=-0.001), dict(wape_ic_alto=-0.001), dict(cobertura=0.83),
                                    dict(f3=-0.002)])
def test_seleccion_descarta_al_que_falla_una_condicion(cambio):
    elegido, detalle = dp.regla_seleccion([fila("A", 100), fila("B", 90, **cambio)])
    assert elegido == "A" and not detalle.set_index("id").loc["B", "elegible"]


def test_seleccion_sin_candidatos_que_cumplan_es_p0():
    assert dp.regla_seleccion([fila("A", 100, f3=-0.01), fila("B", 90, ic_bajo=-0.01)])[0] == "P0"
