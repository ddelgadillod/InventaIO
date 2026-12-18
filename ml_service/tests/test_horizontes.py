"""
INV-80 — Los modelos de 7 y 30 días hábiles en el servicio: el cargador los ofrece solo si están completos y con su
horizonte, y /api/predict elige el modelo por el horizonte pedido o por el largo exacto del rango (docs/INV-80-requerimientos.md).
Los paquetes de prueba son los de 15 días con otro horizonte: sirven para la tubería, no para las cifras.
"""
import json
import shutil

import joblib
import pandas as pd
import pytest

from core.modelo_loader import RAMAS, ModeloLoader
from prediccion.servicio import _rango_aa
from tests.conftest import MODELOS_DIR


def carpeta_con_horizontes(tmp_path, horizontes=(7, 30), quitar=None, horizonte_paquete=None):
    """Una copia de models/ con los paquetes de `horizontes` de prueba (los de 15 con otro horizonte) y sin los reales."""
    destino = tmp_path / "models"
    shutil.copytree(MODELOS_DIR, destino, ignore=shutil.ignore_patterns("nivel1_h*"))
    parametros = json.loads((MODELOS_DIR / "nivel1_parametros_features.json").read_text())
    for h in horizontes:
        for rama in RAMAS:
            paquete = joblib.load(MODELOS_DIR / f"nivel1_{rama}.joblib")
            paquete["horizonte"] = horizonte_paquete or h
            joblib.dump(paquete, destino / f"nivel1_h{h}_{rama}.joblib")
        (destino / f"nivel1_h{h}_parametros_features.json").write_text(json.dumps({**parametros, "horizonte": h}))
        (destino / f"nivel1_h{h}_metadata.json").write_text(json.dumps({"fecha_generacion": f"2026-12-18 (h{h})"}))
    if quitar:
        (destino / quitar).unlink()
    return destino


@pytest.fixture(scope="module")
def cargador_7_y_30(tmp_path_factory, modelo_loader):
    cargador = ModeloLoader(carpeta_con_horizontes(tmp_path_factory.mktemp("horizontes")))
    cargador.cargar_todos()
    return cargador


@pytest.fixture()
def cliente(app_client, cargador_7_y_30):
    from main import app
    original = app.state.modelo_loader
    app.state.modelo_loader = cargador_7_y_30
    yield app_client
    app.state.modelo_loader = original


def _predict(cliente, **campos):
    return cliente.post("/api/predict", json={"producto_id": "P1", "sucursal_id": "PRINCIPAL", "horizonte": 15, **campos})


# ── El cargador ──────────────────────────────────────
def test_el_cargador_ofrece_los_horizontes_con_paquete(cargador_7_y_30):
    assert cargador_7_y_30.horizontes == [7, 15, 30]
    siete = cargador_7_y_30.para_horizonte(7)
    assert siete.parametros_features["horizonte"] == 7 and siete.get("intermitente")["horizonte"] == 7
    assert siete.fecha_entrenamiento == "2026-12-18 (h7)"
    assert siete.parametros_temporada == cargador_7_y_30.parametros_temporada
    assert cargador_7_y_30.para_horizonte(15) is cargador_7_y_30


@pytest.fixture(scope="module")
def cargador_solo_15(tmp_path_factory, modelo_loader):
    cargador = ModeloLoader(carpeta_con_horizontes(tmp_path_factory.mktemp("solo15"), horizontes=()))
    cargador.cargar_todos()
    return cargador


def test_sin_paquetes_extra_solo_hay_15_dias(cargador_solo_15):
    assert cargador_solo_15.horizontes == [15]
    with pytest.raises(KeyError, match="7 días"):
        cargador_solo_15.para_horizonte(7)


def test_los_paquetes_reales_de_7_y_30_cargan(modelo_loader):
    """Los que entraron por la evaluación preregistrada (notebooks/22_horizontes.py), con sus features y su horizonte."""
    assert modelo_loader.horizontes == [7, 15, 30]
    for h in (7, 30):
        modelos = modelo_loader.para_horizonte(h)
        assert all(modelos.get(r)["horizonte"] == h for r in RAMAS) and modelos.fecha_entrenamiento


def test_un_horizonte_incompleto_no_arranca(tmp_path, modelo_loader):
    cargador = ModeloLoader(carpeta_con_horizontes(tmp_path, (7,), quitar="nivel1_h7_suave_perecedero.joblib"))
    with pytest.raises(FileNotFoundError, match="incompleto"):
        cargador.cargar_todos()


def test_un_paquete_con_otro_horizonte_no_arranca(tmp_path, modelo_loader):
    cargador = ModeloLoader(carpeta_con_horizontes(tmp_path, (30,), horizonte_paquete=15))
    with pytest.raises(ValueError, match="no es 30"):
        cargador.cargar_todos()


def test_la_venta_del_anio_anterior_se_mide_en_la_ventana_del_horizonte(bodega_falsa):
    cal = bodega_falsa.calendario()
    desde = pd.Timestamp("2025-06-09")
    for h in (7, 15, 30):
        rango = _rango_aa(cal, desde, {"horizonte": h})
        dias = cal.proximos_habiles(desde, h)
        if rango is not None:
            assert rango == (dias[0] - pd.Timedelta(days=364), dias[-1] - pd.Timedelta(days=364))


# ── /api/predict ─────────────────────────────────────
def test_horizonte_de_7_dias(cliente):
    r = _predict(cliente, horizonte=7)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["horizonte_dias"], body["rango"], body["modelo_entrenado_en"]) == (7, None, "2026-12-18 (h7)")
    assert body["intervalo_confianza"]["limite_superior"] >= body["prediccion_q50"]
    assert "7 días hábiles" in body["interpretacion"]


def test_un_rango_de_exactamente_7_o_30_dias_usa_su_modelo(cliente):
    siete = _predict(cliente, fecha_inicio="2025-07-10", fecha_fin="2025-07-16").json()
    assert (siete["horizonte_dias"], siete["rango"], siete["ventana_desde"], siete["ventana_hasta"]) == (
        7, None, "2025-07-10", "2025-07-16")
    treinta = _predict(cliente, fecha_inicio="2025-07-10", fecha_fin="2025-08-08").json()
    assert (treinta["horizonte_dias"], treinta["rango"], treinta["ventana_hasta"]) == (30, None, "2025-08-08")
    assert treinta["prediccion_q50"] != siete["prediccion_q50"]


def test_un_rango_de_otro_largo_sigue_aproximado(cliente):
    body = _predict(cliente, fecha_inicio="2025-07-10", fecha_fin="2025-07-19").json()
    assert body["horizonte_dias"] == 15 and body["rango"]["aproximado"] and body["rango"]["dias_habiles"] == 10


def test_un_rango_de_15_dias_es_el_modelo_de_15(cliente):
    body = _predict(cliente, fecha_inicio="2025-07-10", fecha_fin="2025-07-24").json()
    assert (body["horizonte_dias"], body["rango"], body["ventana_hasta"]) == (15, None, "2025-07-24")


def test_con_fecha_fin_manda_el_rango(cliente):
    body = _predict(cliente, horizonte=30, fecha_inicio="2025-07-10", fecha_fin="2025-07-16").json()
    assert body["horizonte_dias"] == 7


def test_horizonte_sin_modelo_responde_422_con_los_disponibles(app_client, cargador_solo_15):
    from main import app
    original, app.state.modelo_loader = app.state.modelo_loader, cargador_solo_15
    try:
        r = _predict(app_client, horizonte=7)
    finally:
        app.state.modelo_loader = original
    assert r.status_code == 422 and "15 días hábiles" in r.json()["detail"] and "horizonte=7" in r.json()["detail"]


def test_con_los_paquetes_reales_la_semana_y_el_mes_tienen_su_reposicion(app_client):
    semana = _predict(app_client, horizonte=7).json()
    mes = _predict(app_client, horizonte=30).json()
    assert (semana["horizonte_dias"], mes["horizonte_dias"]) == (7, 30)
    assert semana["prediccion_q50"] < mes["prediccion_q50"]
    assert semana["intervalo_confianza"]["limite_superior"] < mes["intervalo_confianza"]["limite_superior"]


def test_horizonte_que_no_existe(cliente):
    r = _predict(cliente, horizonte=10)
    assert r.status_code == 422 and "7, 15 o 30" in r.json()["detail"]
