"""
INV-73 — GET /api/ml/calibracion: solo el gerente, la respuesta de ml_service con su forma, y sus errores.
"""
import httpx
import pytest

RESULTADO = {
    "hu": "INV-73", "mes_evaluado": "2026-09", "fecha_datos": "2026-09-30", "fecha_inventario": "2026-09-30",
    "origenes": {"n": 6, "desde": "2026-08-21", "hasta": "2026-09-15", "horizonte": 15}, "fuente": "reconstruidas",
    "version_datos": {"fecha": "2026-09-30", "huella": "abc"}, "version_modelo": "def", "simulada": None,
    "filas": 600, "sin_historia": 3, "regla": {"tolerancia": 0.05, "limite": 0.03, "minimo_filas": 200},
    "estado": "fuera", "fuera": 1, "desvio_maximo": 0.073,
    "acciones": [{"rama": "intermitente", "accion": "reestimar el ajuste por estrato, sin tocar el modelo"}],
    "grupos": [
        {"rama": "intermitente", "estrato": None, "filas": 600, "cobertura": 0.86, "objetivo": 0.893,
         "desvio": -0.033, "estado": "limite"},
        {"rama": "intermitente", "estrato": "cabeza", "filas": 300, "cobertura": 0.82, "objetivo": 0.893,
         "desvio": -0.073, "estado": "fuera"},
    ],
    "calculado_en": "2026-12-12T20:00:00+00:00", "segundos": 35.0,
}


def get(ctx):
    return ctx.http.get("/api/ml/calibracion")


def test_el_gerente_ve_la_calibracion(ctx, ml):
    ml.respuestas["/api/calibracion"] = {"estado_calculo": "listo", "resultado": RESULTADO, "detalle": None}
    r = get(ctx.como("gerente"))
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["estado_calculo"] == "listo"
    resultado = cuerpo["resultado"]
    assert resultado["mes_evaluado"] == "2026-09" and resultado["origenes"]["n"] == 6
    assert [g["estado"] for g in resultado["grupos"]] == ["limite", "fuera"]
    assert resultado["acciones"][0]["rama"] == "intermitente"
    assert "version_datos" not in resultado and "segundos" not in resultado      # solo lo que usa la tarjeta


def test_calculando_y_error(ctx, ml):
    ml.respuestas["/api/calibracion"] = {"estado_calculo": "calculando", "resultado": None, "detalle": None}
    assert get(ctx.como("gerente")).json() == {"estado_calculo": "calculando", "resultado": None, "detalle": None}
    ml.respuestas["/api/calibracion"] = {"estado_calculo": "error", "resultado": None, "detalle": "LookupError: x"}
    assert get(ctx).json()["detalle"] == "LookupError: x"


@pytest.mark.parametrize("rol, sucursal", [("admin_sucursal", 1), ("admin_bodega", 5)])
def test_los_demas_roles_no_la_ven(ctx, ml, rol, sucursal):
    ml.respuestas["/api/calibracion"] = {"estado_calculo": "listo", "resultado": RESULTADO, "detalle": None}
    r = get(ctx.como(rol, sucursal))
    assert r.status_code == 403
    assert ml.llamadas["/api/calibracion"] == 0


def test_errores_de_ml_service(ctx, ml):
    ml.fallas["/api/calibracion"] = (503, {"detail": "No se pudo calcular la calibración: LookupError"})
    r = get(ctx.como("gerente"))
    assert r.status_code == 503 and "LookupError" in r.json()["detail"]
    ml.fallas["/api/calibracion"] = httpx.ConnectError("caído")
    assert get(ctx).status_code == 503
