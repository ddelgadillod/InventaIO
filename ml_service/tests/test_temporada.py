"""INV-81 — La temporada en el servicio: estacionales, venta del año anterior (igual en la matriz y en el servicio),
crecimiento, piso, su aplicación en el pronóstico de un par y del lote, la interpretación y la bodega."""
import dataclasses

import numpy as np
import pandas as pd
import pytest

from prediccion import bodega as modulo_bodega
from prediccion import temporada as tp
from prediccion.features import Calendario, features_par
from prediccion.interpretacion import generar_interpretacion
from prediccion.servicio import pronosticar_lote, pronosticar_par
from tests.conftest import BodegaFalsa, marcas_calendario


# ── Funciones puras ──────────────────────────────────
def test_rango_del_anio_anterior_y_sin_dato():
    h = pd.date_range("2024-01-01", "2025-12-31", freq="D")
    assert tp.rango_anio_anterior(h, "2025-12-14", "2025-12-28") == (pd.Timestamp("2024-12-15"), pd.Timestamp("2024-12-29"))
    assert tp.rango_anio_anterior(h, "2024-06-01", "2024-06-15") is None                  # antes de la historia
    con_hueco = h[~((h >= "2024-11-01") & (h <= "2024-12-31"))]
    assert tp.rango_anio_anterior(con_hueco, "2025-12-14", "2025-12-28") is None         # hueco de la bodega
    assert tp.rango_anio_anterior(pd.DatetimeIndex([]), "2025-12-14", "2025-12-28") is None


def test_una_semana_tambien_tiene_anio_anterior():
    """INV-80: con el mínimo fijo de 10, una ventana de 7 días quedaba siempre sin dato; ahora pide dos tercios (5)."""
    h = pd.date_range("2024-07-01", "2025-12-31", freq="D")
    assert tp.rango_anio_anterior(h, "2025-12-18", "2025-12-24") == (pd.Timestamp("2024-12-19"), pd.Timestamp("2024-12-25"))
    con_hueco = h[(h < "2024-12-21") | (h > "2024-12-24")]                                  # 3 días en la semana
    assert tp.rango_anio_anterior(con_hueco, "2025-12-18", "2025-12-24") is None
    medio_hueco = h[(h < "2024-12-23") | (h > "2024-12-24")]                                # 5 días en la semana
    assert tp.rango_anio_anterior(medio_hueco, "2025-12-18", "2025-12-24") is not None
    # con 15 y 30 días el mínimo sigue en 10
    pocos = h[(h < "2024-12-19") | (h > "2025-01-08")]                                      # 7 + 2 = 9 días hábiles en 30
    assert tp.rango_anio_anterior(pocos, "2025-12-11", "2026-01-09") is None


def test_venta_en_el_rango():
    u = pd.Series([1.0, 2.0, 4.0], index=pd.to_datetime(["2024-12-14", "2024-12-15", "2024-12-30"]))
    assert tp.venta_en(u, (pd.Timestamp("2024-12-15"), pd.Timestamp("2024-12-29"))) == 2.0
    assert np.isnan(tp.venta_en(u, None))


def test_la_matriz_y_el_servicio_dan_la_misma_venta_del_anio_anterior():
    """Paridad: la versión por matriz (evaluación y reentrenamiento) y la de un par (servicio)."""
    h = pd.date_range("2023-01-02", "2025-12-31", freq="D")
    h = h[~((h >= "2023-11-01") & (h <= "2023-12-31"))]
    rng = np.random.default_rng(3)
    x = rng.poisson(2, (len(h), 3)).astype(float) * (rng.random((len(h), 3)) < 0.4)
    acum = tp.acumulada(x)
    for inicio, fin in [("2025-12-14", "2025-12-30"), ("2024-12-14", "2024-12-30"), ("2025-03-01", "2025-03-17")]:
        matriz = tp.venta_anio_anterior(acum, h, inicio, fin)
        rango = tp.rango_anio_anterior(h, inicio, fin)
        servicio = [tp.venta_en(pd.Series(x[:, j], index=h)[x[:, j] > 0], rango) for j in range(3)]
        np.testing.assert_array_equal(matriz, servicio)


def test_crecimiento():
    h = pd.date_range("2023-01-01", "2024-12-31", freq="D")
    assert tp.crecimiento(pd.Series(np.where(h.year == 2024, 120.0, 100.0), index=h), "2024-11-30") == pytest.approx(1.2)
    assert tp.crecimiento(pd.Series(100.0, index=h[h.year == 2024]), "2024-11-30") == 1.0
    assert tp.crecimiento(None, "2024-11-30") == 1.0
    assert tp.crecimiento(pd.Series(100.0, index=h[:30]), "2024-11-30") == 1.0


def test_aplicar_piso():
    p50, pneg = tp.aplicar_piso([5, 5, 5], [10, 10, 10], [100, 100, np.nan], [True, False, True], 0.5, 1.2)
    assert p50.tolist() == [60, 5, 5] and pneg.tolist() == [60, 10, 10]


PARAMETROS = {"rama": "intermitente", "factor_piso": 1.0}


@pytest.mark.parametrize("parametros, estacionales, codigo, rama, venta", [
    (None, frozenset({"NAV"}), "NAV", "intermitente", 100.0),
    (PARAMETROS, None, "NAV", "intermitente", 100.0),
    (PARAMETROS, frozenset({"NAV"}), "OTRO", "intermitente", 100.0),
    (PARAMETROS, frozenset({"NAV"}), "NAV", "suave_no_perecedero", 100.0),
    (PARAMETROS, frozenset({"NAV"}), "NAV", "intermitente", float("nan")),
    (PARAMETROS, frozenset({"NAV"}), "NAV", "intermitente", None),
])
def test_piso_no_aplica(parametros, estacionales, codigo, rama, venta):
    assert tp.piso_par(parametros, estacionales, codigo, rama, venta, 1.1) is None


def test_piso_aplica():
    assert tp.piso_par(PARAMETROS, frozenset({"NAV"}), "NAV", "intermitente", 100.0, 1.1) == pytest.approx(110.0)


def test_estacionales_y_sin_datos():
    meses = {(a, m) for a in (2023, 2024) for m in range(1, 13)}
    mensual = pd.DataFrame([dict(codigo_item=c, anio=a, mes=m, unidades=u) for a in (2023, 2024)
                            for c, m, u in [("NAV", 11, 20.0), ("NAV", 12, 80.0), *[("PAN", m, 20.0) for m in (3, 6, 9, 12)]]])
    assert tp.codigos_estacionales(mensual, meses) == frozenset({"NAV"})
    vacio = tp.estacionales(mensual.iloc[0:0], meses)
    assert vacio.empty and "estacional" in vacio.columns


# ── En el servicio ───────────────────────────────────
# la ventana que sigue al 30-jun-2025 es del 1 al 15-jul-2025; un año antes (364 días), del 2 al 16-jul-2024
VENTANA_AA = pd.date_range("2024-07-02", "2024-07-16", freq="D")


@pytest.fixture
def calendario():
    habiles = pd.date_range("2024-01-01", "2025-06-30", freq="D")
    return Calendario(habiles=habiles, marcas=marcas_calendario(pd.date_range("2024-01-01", "2025-09-30", freq="D")),
                      totales=pd.Series(100.0, index=habiles), estacionales=frozenset({"NAV"}))


@pytest.fixture
def navideno():
    """Una venta por semana todo el año y 10 diarias en las mismas fechas de la ventana un año antes."""
    habiles = pd.date_range("2024-01-01", "2025-06-30", freq="D")
    u = pd.Series(1.0, index=habiles[::7])
    return u.add(pd.Series(10.0, index=VENTANA_AA), fill_value=0.0)


def producto(codigo):
    return {"codigo_item": codigo, **BodegaFalsa.PRODUCTO_BASE}


def test_features_traen_la_venta_del_anio_anterior(calendario, navideno, modelo_loader):
    f = features_par(navideno, calendario, "2025-06-30", "2025-06-30", modelo_loader.parametros_features, producto("NAV"))
    esperada = float(navideno.loc[VENTANA_AA[0]:VENTANA_AA[-1]].sum())
    assert f["venta_aa"] == esperada
    assert f["venta_aa_rel"] == pytest.approx(esperada / (f["nivel_medio_60d"] * 15 + 1))


def test_el_piso_sube_al_estacional_y_no_toca_a_los_demas(calendario, navideno, modelo_loader):
    con = pronosticar_par(modelo_loader, producto("NAV"), "PRINCIPAL", navideno, calendario, "2025-06-30")
    sin = pronosticar_par(modelo_loader, producto("NAV"), "PRINCIPAL", navideno,
                          dataclasses.replace(calendario, estacionales=frozenset()), "2025-06-30")
    venta = float(navideno.loc[VENTANA_AA[0]:VENTANA_AA[-1]].sum())
    assert con.rama == "intermitente" and con.venta_anio_anterior == venta and con.piso_temporada == pytest.approx(venta)
    assert con.q50 >= venta and con.limite_superior >= venta
    assert sin.piso_temporada is None and sin.venta_anio_anterior is None and sin.q50 < venta


def test_sin_parametros_de_temporada_no_hay_piso(calendario, navideno, modelo_loader, monkeypatch):
    monkeypatch.setattr(modelo_loader, "parametros_temporada", None)
    p = pronosticar_par(modelo_loader, producto("NAV"), "PRINCIPAL", navideno, calendario, "2025-06-30")
    assert p.piso_temporada is None


def test_el_lote_da_lo_mismo_que_el_par(calendario, navideno, modelo_loader):
    par = pronosticar_par(modelo_loader, producto("NAV"), "PRINCIPAL", navideno, calendario, "2025-06-30")
    (lote,) = pronosticar_lote(modelo_loader, [(producto("NAV"), "PRINCIPAL", navideno)], calendario, "2025-06-30")
    assert lote == par


def test_con_fecha_de_operacion_mide_la_ventana_que_sigue_a_esa_fecha(calendario, navideno, modelo_loader):
    """Como el factor de calendario (INV-62): datos al 30-jun y ventana del 16 al 30-jul; un año antes, del 17 al 31-jul."""
    p = pronosticar_par(modelo_loader, producto("NAV"), "PRINCIPAL", navideno, calendario, "2025-06-30",
                        inicio=pd.Timestamp("2025-07-15"))
    assert p.venta_anio_anterior == float(navideno.loc["2024-07-17":"2024-07-31"].sum()) == 2.0


def test_interpretacion_con_piso():
    texto = generar_interpretacion("intermitente", 120.0, 120.0, 0.893, 15, venta_anio_anterior=110.0, piso_temporada=120.0)
    assert "Producto de temporada" in texto and "110 unidades" in texto
    assert "temporada" not in generar_interpretacion("intermitente", 1.0, 3.0, 0.893, 15)


# ── En la bodega ─────────────────────────────────────
class _Conexion:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Motor:
    def connect(self):
        return _Conexion()


def test_la_bodega_calcula_la_temporada_solo_con_datos_nuevos(monkeypatch):
    habiles = pd.date_range("2023-01-01", "2024-12-31", freq="D")
    lecturas = []

    def leer(sql, con, parse_dates=None, params=None):
        lecturas.append(sql)
        if sql is modulo_bodega.SQL_HABILES:
            return pd.DataFrame({"fecha": habiles})
        if sql is modulo_bodega.SQL_MARCAS:
            return marcas_calendario(habiles).reset_index().rename(columns={"index": "fecha"})
        if sql is modulo_bodega.SQL_TOTALES:
            return pd.DataFrame({"fecha": habiles, "unidades": 100})
        return pd.DataFrame([dict(codigo_item="NAV", anio=a, mes=m, unidades=u) for a in (2023, 2024)
                             for m, u in [(11, 20), (12, 80)]])

    monkeypatch.setattr(modulo_bodega.pd, "read_sql", leer)
    b = modulo_bodega.BodegaPostgres(_Motor(), cache_segundos=0)
    c = b.calendario()
    assert c.estacionales == frozenset({"NAV"}) and len(c.totales) == len(habiles)
    b.calendario()                                       # la caché vence, pero los datos son los mismos
    assert lecturas.count(modulo_bodega.SQL_TOTALES) == 1 and lecturas.count(modulo_bodega.SQL_MENSUAL) == 1


def _bodega_con_lecturas(monkeypatch, demora=0.0):
    """BodegaPostgres con pd.read_sql simulado; devuelve la bodega y la lista de consultas leídas."""
    import time as reloj
    habiles = pd.date_range("2023-01-01", "2024-12-31", freq="D")
    lecturas = []

    def leer(sql, con, parse_dates=None, params=None):
        lecturas.append(sql)
        if sql is modulo_bodega.SQL_HABILES:
            return pd.DataFrame({"fecha": habiles})
        if sql is modulo_bodega.SQL_MARCAS:
            return marcas_calendario(habiles).reset_index().rename(columns={"index": "fecha"})
        reloj.sleep(demora)
        if sql is modulo_bodega.SQL_TOTALES:
            return pd.DataFrame({"fecha": habiles, "unidades": 100})
        return pd.DataFrame([dict(codigo_item="NAV", anio=a, mes=m, unidades=u) for a in (2023, 2024)
                             for m, u in [(11, 20), (12, 80)]])

    monkeypatch.setattr(modulo_bodega.pd, "read_sql", leer)
    return modulo_bodega.BodegaPostgres(_Motor(), cache_segundos=600), lecturas


def test_la_salud_no_calcula_la_temporada(monkeypatch):
    b, lecturas = _bodega_con_lecturas(monkeypatch)
    c = b.calendario(temporada=False)
    assert c.estacionales is None and c.totales is None
    assert modulo_bodega.SQL_TOTALES not in lecturas and modulo_bodega.SQL_MENSUAL not in lecturas
    assert b.calendario().estacionales == frozenset({"NAV"}) and b.calendario() is b.calendario()


def test_peticiones_simultaneas_calculan_la_temporada_una_vez(monkeypatch):
    import threading
    b, lecturas = _bodega_con_lecturas(monkeypatch, demora=0.2)
    resultados = []
    hilos = [threading.Thread(target=lambda: resultados.append(b.calendario().estacionales)) for _ in range(5)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert resultados == [frozenset({"NAV"})] * 5
    assert lecturas.count(modulo_bodega.SQL_TOTALES) == 1 and lecturas.count(modulo_bodega.SQL_MENSUAL) == 1


def test_precalentar_no_falla_si_la_bodega_no_responde(caplog):
    from main import precalentar_temporada

    class Caida:
        def calendario(self):
            raise ConnectionError("sin bodega")

    precalentar_temporada(Caida())
    assert "No se precalculó la temporada" in caplog.text
