"""
INV-73 — El lote de las predicciones servidas (prediccion/lote_servido.py) y su ruta interna GET /api/predicciones/lote.
"""
import gzip
import io
from datetime import datetime

import pandas as pd
import pytest

from main import app
from prediccion import lote_servido as ls
from prediccion.operacion import ZONA_BOGOTA
from prediccion.servicio import pronosticar_par
from tests.conftest import BodegaFalsa


@pytest.fixture()
def bodega():
    b = BodegaFalsa()
    for codigo in ("P1", "P2", "P3"):
        b.agregar_stock(codigo, "PRINCIPAL", 10)
    return b


def test_lote_igual_a_lo_que_sirve_el_servicio(bodega, modelo_loader, monkeypatch):
    monkeypatch.delenv("FECHA_OPERACION")
    ahora = datetime(2025, 7, 7, 14, 0, tzinfo=ZONA_BOGOTA)
    tabla = ls.lote_servido(bodega, modelo_loader, ahora=ahora)
    assert list(tabla.columns) == ls.COLUMNAS
    assert list(tabla["codigo_item"]) == ["P1", "P2"]                 # P3 no tiene historia suficiente: no se sirve
    fila = tabla.iloc[0]
    assert (fila["fecha_guardado"], fila["fecha_datos"], fila["fecha_operacion"]) == ("2025-07-07", "2025-06-30",
                                                                                      "2025-07-07")
    assert (fila["ventana_desde"], fila["ventana_hasta"]) == ("2025-07-08", "2025-07-22")
    calendario = bodega.calendario()
    for _, f in tabla.iterrows():
        serie = bodega.ventas_diarias(f["codigo_item"], "PRINCIPAL", "2025-06-30")
        esperado = pronosticar_par(modelo_loader, bodega.producto(f["codigo_item"]), "PRINCIPAL", serie, calendario,
                                   pd.Timestamp("2025-06-30"), inicio=pd.Timestamp("2025-07-07"))
        assert (f["rama"], f["objetivo"]) == (esperado.rama, esperado.alpha_negocio)
        assert f["q50"] == pytest.approx(esperado.q50) and f["limite"] == pytest.approx(esperado.limite_superior)
    assert tabla["version_modelo"].nunique() == 1


def test_csv_comprimido_ida_y_vuelta(bodega, modelo_loader):
    tabla = ls.lote_servido(bodega, modelo_loader)
    contenido = ls.a_csv_gz(tabla)
    assert contenido == ls.a_csv_gz(tabla)                             # los mismos bytes para el mismo lote
    leida = pd.read_csv(io.BytesIO(gzip.decompress(contenido)), dtype={"codigo_item": str, "sucursal": str})
    assert list(leida["codigo_item"]) == list(tabla["codigo_item"])
    assert leida["limite"].tolist() == pytest.approx(tabla["limite"].tolist())


def test_ruta_del_lote(app_client, bodega_falsa):
    bodega_falsa.agregar_stock("P1", "PRINCIPAL", 5)
    respuesta = app_client.get("/api/predicciones/lote")
    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"] == "application/gzip" and respuesta.headers["x-pares"] == "1"
    tabla = pd.read_csv(io.BytesIO(gzip.decompress(respuesta.content)), dtype={"codigo_item": str})
    assert list(tabla["codigo_item"]) == ["P1"]


def test_ruta_del_lote_sin_bodega(app_client):
    class BodegaVacia(BodegaFalsa):
        def calendario(self):
            raise LookupError("la bodega no tiene ventas cargadas")

    app.state.bodega = BodegaVacia()
    respuesta = app_client.get("/api/predicciones/lote")
    assert respuesta.status_code == 503 and "LookupError" in respuesta.json()["detail"]
