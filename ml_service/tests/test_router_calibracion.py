"""
INV-73 — GET /api/calibracion: el cálculo en segundo plano, la memoria por versión, los errores con espera y el candado
que comparte con el lote.
"""
import pandas as pd
import pytest

from main import app
from prediccion import router_calibracion as rc
from tests.conftest import BodegaFalsa


@pytest.fixture()
def bodega():
    b = BodegaFalsa()
    for codigo in ("P1", "P2", "P3"):
        b.agregar_stock(codigo, "PRINCIPAL", 10)
    return b


class Reloj:
    def __init__(self):
        self.ahora = 0.0

    def __call__(self):
        return self.ahora


def esperar(monitor):
    monitor.hilo.join(timeout=60)
    assert not monitor.hilo.is_alive()


def test_calcula_en_segundo_plano_y_guarda_por_version(bodega, modelo_loader):
    monitor = rc.MonitorCalibracion()
    primero = monitor.consultar(bodega, modelo_loader)
    assert primero == {"estado_calculo": "calculando", "resultado": None, "detalle": None}
    hilo = monitor.hilo
    assert monitor.consultar(bodega, modelo_loader)["estado_calculo"] in ("calculando", "listo")
    esperar(monitor)
    listo = monitor.consultar(bodega, modelo_loader)
    assert listo["estado_calculo"] == "listo" and listo["resultado"]["mes_evaluado"] == "2025-06"
    assert monitor.hilo is hilo                       # con la misma versión no vuelve a calcular

    bodega._fecha_inventario = pd.Timestamp("2025-06-27")    # otra foto: otra clave
    assert monitor.consultar(bodega, modelo_loader)["estado_calculo"] == "calculando"
    esperar(monitor)
    assert monitor.consultar(bodega, modelo_loader)["estado_calculo"] == "listo"


def test_error_con_espera_antes_de_reintentar(modelo_loader):
    reloj = Reloj()
    monitor = rc.MonitorCalibracion(espera_error=900, reloj=reloj)
    sin_pares = BodegaFalsa()                             # la foto vacía: no hay pares servidos
    assert monitor.consultar(sin_pares, modelo_loader)["estado_calculo"] == "calculando"
    esperar(monitor)
    error = monitor.consultar(sin_pares, modelo_loader)
    assert error["estado_calculo"] == "error" and error["detalle"].startswith("LookupError")
    hilo = monitor.hilo
    reloj.ahora = 899
    assert monitor.consultar(sin_pares, modelo_loader)["estado_calculo"] == "error" and monitor.hilo is hilo
    reloj.ahora = 901
    assert monitor.consultar(sin_pares, modelo_loader)["estado_calculo"] == "calculando" and monitor.hilo is not hilo
    esperar(monitor)


def test_el_calculo_espera_al_lote(bodega, modelo_loader):
    monitor = rc.MonitorCalibracion()
    with rc.CANDADO_PESADO:                               # como si el lote estuviera corriendo
        monitor.consultar(bodega, modelo_loader)
        monitor.hilo.join(timeout=0.5)
        assert monitor.hilo.is_alive()
    esperar(monitor)
    assert monitor.consultar(bodega, modelo_loader)["estado_calculo"] == "listo"


def test_ruta_de_la_calibracion(app_client, bodega_falsa):
    bodega_falsa.agregar_stock("P1", "PRINCIPAL", 5)
    app.state.monitor_calibracion = None
    respuesta = app_client.get("/api/calibracion")
    assert respuesta.status_code == 200 and respuesta.json()["estado_calculo"] == "calculando"
    esperar(app.state.monitor_calibracion)
    cuerpo = app_client.get("/api/calibracion").json()
    assert cuerpo["estado_calculo"] == "listo"
    assert {"mes_evaluado", "estado", "grupos", "origenes"} <= set(cuerpo["resultado"])
    app.state.monitor_calibracion = None


def test_ruta_de_la_calibracion_sin_bodega(app_client):
    class BodegaVacia(BodegaFalsa):
        def calendario(self):
            raise LookupError("la bodega no tiene ventas cargadas")

    app.state.bodega = BodegaVacia()
    app.state.monitor_calibracion = None
    respuesta = app_client.get("/api/calibracion")
    assert respuesta.status_code == 503 and "LookupError" in respuesta.json()["detail"]
