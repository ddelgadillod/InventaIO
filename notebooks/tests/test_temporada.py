"""INV-81 — Pruebas sintéticas de `temporada.py`: la regla de estacional, la venta del año anterior con el hueco de la
bodega, el crecimiento, el piso y las reglas de decisión."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import temporada as tp  # noqa: E402


def mensual_de(series: dict, anios=(2023, 2024)):
    """series: {codigo: {mes: unidades}} repetidas cada año de `anios`."""
    filas = [dict(codigo_item=c, anio=a, mes=m, unidades=float(u)) for c, por_mes in series.items() for a in anios
             for m, u in por_mes.items()]
    return pd.DataFrame(filas)


def todos_los_meses(anios=(2023, 2024)):
    return {(a, m) for a in anios for m in range(1, 13)}


# ── Regla de estacional ──────────────────────────────
def test_navideno_es_estacional_y_el_de_todo_el_anio_no():
    m = mensual_de({"NAV": {11: 20, 12: 80, 6: 2}, "PAN": {mes: 30 for mes in range(1, 13)}})
    t = tp.estacionales(m, todos_los_meses())
    assert t.loc["NAV", "estacional"] and t.loc["NAV", "mes_inicio"] == 11 and t.loc["NAV", "temporadas"] == 2
    assert not t.loc["PAN", "estacional"]


def test_diciembre_y_enero_cuentan_como_seguidos():
    m = mensual_de({"ANIO_NUEVO": {12: 50, 1: 50, 7: 3}})
    t = tp.estacionales(m, todos_los_meses())
    assert t.loc["ANIO_NUEVO", "estacional"] and t.loc["ANIO_NUEVO", "mes_inicio"] == 12


def test_una_sola_temporada_no_alcanza_si_hay_dos_con_datos():
    m = pd.concat([mensual_de({"UNA_VEZ": {11: 40, 12: 60}}, anios=(2024,)),
                   mensual_de({"UNA_VEZ": {3: 1}}, anios=(2023,))])
    t = tp.estacionales(m, todos_los_meses())
    assert t.loc["UNA_VEZ", "temporadas"] == 1 and t.loc["UNA_VEZ", "temporadas_con_datos"] == 2
    assert not t.loc["UNA_VEZ", "estacional"]


def test_con_el_hueco_basta_la_unica_temporada_con_datos():
    """Como la temporada 2024: noviembre y diciembre de 2022 no tienen datos, así que solo cuenta 2023."""
    con_datos = {(2022, m) for m in range(1, 11)} | {(2023, m) for m in range(1, 13)} | {(2024, m) for m in range(1, 11)}
    m = pd.concat([mensual_de({"NAV": {11: 30, 12: 90}}, anios=(2023,)), mensual_de({"NAV": {2: 2}}, anios=(2022, 2024))])
    t = tp.estacionales(m, con_datos)
    assert t.loc["NAV", "temporadas_con_datos"] == 1 and t.loc["NAV", "estacional"]


def test_promedio_por_mes_compensa_los_meses_con_menos_anios():
    """Con tres eneros y un solo diciembre, la suma favorece a enero; el promedio por año con datos, no."""
    con_datos = {(a, m) for a in (2022, 2023, 2024) for m in range(1, 11)} | {(2023, 11), (2023, 12)}
    m = pd.concat([mensual_de({"X": {12: 60}}, anios=(2023,)), mensual_de({"X": {1: 20}}, anios=(2022, 2023, 2024))])
    t = tp.estacionales(m, con_datos)
    assert t.loc["X", "participacion"] == pytest.approx(80 / 80)          # (60 + 20) / (60 + 20): todo en dic-ene


def test_pocas_unidades_no_es_estacional():
    t = tp.estacionales(mensual_de({"POCO": {12: 5, 11: 5}}), todos_los_meses())
    assert not t.loc["POCO", "estacional"]


# ── Venta del año anterior ───────────────────────────
def habiles_con_hueco():
    """Días hábiles diarios de 2022 a 2024, sin nov-dic de 2022 (como la bodega)."""
    d = pd.date_range("2022-01-02", "2024-12-31", freq="D")
    return d[~((d >= "2022-11-01") & (d <= "2023-01-01"))]


def test_venta_anio_anterior_suma_las_mismas_fechas_un_anio_antes():
    h = pd.date_range("2023-01-01", "2024-12-31", freq="D")
    x = np.ones((len(h), 2))
    x[:, 1] = 2
    v = tp.venta_anio_anterior(tp.acumulada(x), h, "2024-12-14", "2024-12-28")
    assert v.tolist() == [15.0, 30.0]


def test_venta_anio_anterior_en_el_hueco_es_sin_dato_y_no_cero():
    h = habiles_con_hueco()
    x = np.ones((len(h), 1))
    v = tp.venta_anio_anterior(tp.acumulada(x), h, "2023-12-14", "2023-12-28")       # un año antes: dic-2022, sin datos
    assert np.isnan(v).all()


def test_venta_anio_anterior_antes_de_la_historia_es_sin_dato():
    h = pd.date_range("2023-01-01", "2023-12-31", freq="D")
    assert np.isnan(tp.venta_anio_anterior(tp.acumulada(np.ones((len(h), 1))), h, "2023-06-01", "2023-06-15")).all()


def test_venta_anio_anterior_con_un_par_sin_venta_es_cero():
    h = pd.date_range("2023-01-01", "2024-12-31", freq="D")
    x = np.zeros((len(h), 1))
    assert tp.venta_anio_anterior(tp.acumulada(x), h, "2024-12-14", "2024-12-28").tolist() == [0.0]


# ── Crecimiento y piso ───────────────────────────────
def test_crecimiento_es_la_razon_con_el_anio_anterior():
    h = pd.date_range("2023-01-01", "2024-12-31", freq="D")
    tot = pd.Series(np.where(h.year == 2024, 120.0, 100.0), index=h)
    assert tp.crecimiento(tot, "2024-11-30") == pytest.approx(1.2)


def test_crecimiento_sin_anio_anterior_es_uno():
    h = pd.date_range("2024-01-01", "2024-12-31", freq="D")
    assert tp.crecimiento(pd.Series(100.0, index=h), "2024-11-30") == 1.0


def test_piso_sube_solo_a_los_estacionales_con_venta_del_anio_anterior():
    p50, pneg = tp.aplicar_piso(p50=[5, 5, 5, 50], pneg=[10, 10, 10, 90], venta_aa=[100, 100, np.nan, 100],
                                es_estacional=[True, False, True, True], factor=0.5, crec=1.2)
    assert p50.tolist() == [60, 5, 5, 60] and pneg.tolist() == [60, 10, 10, 90]


# ── Reglas ───────────────────────────────────────────
def fila(cid, costo, est=0.01, resto=0.0, cobertura=0.893):
    return dict(id=cid, costo_est=costo, est_ic_bajo=est, resto_ic_alto=resto, cobertura=cobertura)


def test_seleccion_elige_el_de_menor_costo_de_los_estacionales():
    assert tp.regla_seleccion([fila("V", 100), fila("F", 80), fila("VF", 90)])[0] == "F"


@pytest.mark.parametrize("cambio", [dict(est=-0.001), dict(resto=-0.001), dict(cobertura=0.95)])
def test_seleccion_descarta_al_que_falla(cambio):
    elegido, t = tp.regla_seleccion([fila("V", 100), fila("F", 80, **cambio)])
    assert elegido == "V" and not t.set_index("id").loc["F", "elegible"]


def test_seleccion_sin_elegibles_es_p0():
    assert tp.regla_seleccion([fila("V", 100, est=-0.1), fila("F", 80, resto=-0.2)])[0] == "P0"


def test_confirmacion():
    assert tp.reglas_confirmacion(0.01, 0.0, 0.88)[1]
    assert not tp.reglas_confirmacion(0.01, -0.01, 0.88)[1]


def test_ajuste_estratos():
    ok = tp.regla_ajuste_estratos({"cabeza": 0.87, "medio": 0.90, "cola": 0.70}, {"cabeza": 900, "medio": 900, "cola": 50}, 0.0)
    assert ok[1]                                    # la cola tiene menos de 200 filas: no cuenta
    assert not tp.regla_ajuste_estratos({"cabeza": 0.83, "medio": 0.90}, {"cabeza": 900, "medio": 900}, 0.01)[1]
    assert not tp.regla_ajuste_estratos({"cabeza": 0.88, "medio": 0.80}, {"cabeza": 900, "medio": 900}, 0.01)[1]
    assert not tp.regla_ajuste_estratos({"cabeza": 0.88, "medio": 0.90}, {"cabeza": 900, "medio": 900}, -0.01)[1]
