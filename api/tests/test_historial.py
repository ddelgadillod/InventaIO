"""INV-37 — Las rutas del historial de Vera y el borrado por plazo, con el historial en memoria (sin Postgres):
consentimiento y aviso, solo lo propio (404 a lo ajeno, también para el gerente), borrar y la retención de 90 días."""
import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from core.config import get_settings
from historial import retencion
from historial.repositorio import get_historial, titulo_de
from main import app
from models.usuario import Usuario
from tests.historial_memoria import HistorialMemoria


def persona(id_, rol="admin_sucursal"):
    return Usuario(id=id_, email=f"u{id_}@inventaio.co", nombre=f"U{id_}", rol=rol, id_sucursal=2, activo=True)


@pytest.fixture()
def api():
    historial = HistorialMemoria()
    actual = {"usuario": persona(1)}
    app.dependency_overrides[get_current_user] = lambda: actual["usuario"]
    app.dependency_overrides[get_historial] = lambda: historial

    class Api:
        http = TestClient(app)
        h = historial

        def como(self, usuario):
            actual["usuario"] = usuario
            return self

    yield Api()
    app.dependency_overrides.clear()


def turno(h, id_usuario, pregunta="¿Cuánto arroz hay?", id_=None):
    id_ = id_ or uuid.uuid4()
    h.guardar_turno(id_usuario, id_, pregunta, "Hay 312 unidades.", [{"forma": "tabla", "filas": []}], False)
    return id_


# ── Consentimiento y aviso ──

def test_sin_decision_y_el_aviso_pendiente(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "RESPONSABLE_NOMBRE", "")
    monkeypatch.setattr(get_settings(), "RESPONSABLE_CORREO", "")
    cuerpo = api.http.get("/api/chat/consentimiento").json()
    assert cuerpo["decision"] is None
    assert cuerpo["aviso"] == {"version": "2026-12-12", "retencion_dias": 90,
                               "responsable": {"nombre": None, "correo": None}}


def test_el_aviso_con_el_responsable_de_la_configuracion(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "RESPONSABLE_NOMBRE", "Responsable de prueba")
    monkeypatch.setattr(get_settings(), "RESPONSABLE_CORREO", "responsable@ejemplo.co")
    responsable = api.http.get("/api/chat/consentimiento").json()["aviso"]["responsable"]
    assert responsable == {"nombre": "Responsable de prueba", "correo": "responsable@ejemplo.co"}


def test_aceptar_y_revocar_borra_lo_guardado(api):
    r = api.http.put("/api/chat/consentimiento", json={"aceptado": True})
    assert r.status_code == 200 and r.json()["decision"]["aceptado"] is True
    assert r.json()["decision"]["version_aviso"] == "2026-12-12" and r.json()["conversaciones_borradas"] == 0
    turno(api.h, 1)
    turno(api.h, 1)
    otra = turno(api.h, 2)
    r = api.http.put("/api/chat/consentimiento", json={"aceptado": False})
    assert r.json()["decision"]["aceptado"] is False and r.json()["conversaciones_borradas"] == 2
    assert list(api.h.conversaciones) == [otra]                       # lo de otro usuario no se toca
    assert [d["aceptado"] for d in api.h.decisiones] == [True, False]  # las dos decisiones quedan registradas


@pytest.mark.parametrize("cuerpo", [{}, {"aceptado": "quizás"}, {"aceptado": True, "id_usuario": 2}])
def test_cuerpos_invalidos(api, cuerpo):
    assert api.http.put("/api/chat/consentimiento", json=cuerpo).status_code == 422


# ── Solo lo propio ──

def test_lista_y_detalle_de_las_propias(api):
    vieja = turno(api.h, 1, "¿Qué productos están críticos en GLORIETA y en LA 21 hoy, con su stock y su cobertura?")
    nueva = turno(api.h, 1, "¿Y en la Bodega Central?")
    turno(api.h, 2)
    items = api.http.get("/api/chat/conversaciones").json()["items"]
    assert [i["id"] for i in items] == [str(nueva), str(vieja)] and items[0]["mensajes"] == 2
    assert len(items[1]["titulo"]) == 80 and items[1]["titulo"].endswith("…")
    detalle = api.http.get(f"/api/chat/conversaciones/{vieja}").json()
    assert [m["rol"] for m in detalle["mensajes"]] == ["usuario", "agente"]
    assert detalle["mensajes"][1]["bloques"] == [{"forma": "tabla", "filas": []}]


@pytest.mark.parametrize("rol", ["admin_sucursal", "admin_bodega", "gerente"])
def test_lo_ajeno_es_404_tambien_para_el_gerente(api, rol):
    ajena = turno(api.h, 1)
    api.como(persona(7, rol))
    assert api.http.get("/api/chat/conversaciones").json()["items"] == []
    assert api.http.get(f"/api/chat/conversaciones/{ajena}").status_code == 404
    assert api.http.delete(f"/api/chat/conversaciones/{ajena}").status_code == 404
    assert api.h.es_suya(1, ajena)


def test_borrar_una_y_todas(api):
    una, dos = turno(api.h, 1), turno(api.h, 1)
    assert api.http.delete(f"/api/chat/conversaciones/{una}").status_code == 204
    assert api.http.get(f"/api/chat/conversaciones/{una}").status_code == 404
    assert api.http.delete(f"/api/chat/conversaciones/{uuid.uuid4()}").status_code == 404
    assert api.http.delete("/api/chat/conversaciones").json() == {"borradas": 1}
    assert not api.h.es_suya(1, dos)


def test_id_invalido_y_sin_sesion(api):
    assert api.http.get("/api/chat/conversaciones/no-es-un-uuid").status_code == 422
    app.dependency_overrides.pop(get_current_user)
    for metodo, ruta in [("GET", "/api/chat/consentimiento"), ("GET", "/api/chat/conversaciones"),
                         ("DELETE", "/api/chat/conversaciones")]:
        assert TestClient(app).request(metodo, ruta).status_code == 403


# ── Retención ──

def test_retencion_de_90_dias_por_mensaje(api):
    h = api.h
    hace = {"dias": 91}
    h.ahora = lambda: datetime.now(UTC) - timedelta(days=hace["dias"])
    sola_vieja = turno(h, 1)
    mixta = turno(h, 1)
    hace["dias"] = 89
    turno(h, 1, id_=mixta)
    h.ahora = lambda: datetime.now(UTC)
    # antes del borrado, lo vencido ya no se muestra
    assert [i["id"] for i in api.http.get("/api/chat/conversaciones").json()["items"]] == [str(mixta)]
    assert api.http.get(f"/api/chat/conversaciones/{sola_vieja}").status_code == 404
    assert h.borrar_vencidos() == (4, 1)
    assert list(h.conversaciones) == [mixta] and len(h.conversaciones[mixta]["mensajes"]) == 2


def test_borrado_por_plazo_registra_y_sobrevive_a_un_fallo(caplog):
    caplog.set_level("INFO", logger="inventaio.historial")
    h = HistorialMemoria()
    assert asyncio.run(retencion.borrar_una_vez(h)) == (0, 0)
    assert "borrado por plazo, 0 mensajes y 0 conversaciones" in caplog.text
    assert asyncio.run(retencion.borrar_una_vez(HistorialMemoria(falla=RuntimeError("base caída")))) is None
    assert "el borrado por plazo falló (RuntimeError)" in caplog.text and "base caída" not in caplog.text


def test_borrado_periodico(monkeypatch):
    vueltas = []

    async def dormir(segundos):
        vueltas.append(segundos)
        if len(vueltas) == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(retencion.asyncio, "sleep", dormir)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(retencion.borrar_periodicamente(HistorialMemoria(), horas=24))
    assert vueltas == [86400, 86400]


def test_el_arranque_lanza_y_detiene_la_tarea(monkeypatch):
    llamadas = []

    async def periodico(historial, horas):
        llamadas.append(horas)
        await asyncio.sleep(3600)

    import main

    monkeypatch.setattr(get_settings(), "HISTORIAL_BORRADO_AUTOMATICO", True)
    monkeypatch.setattr(main, "borrar_periodicamente", periodico)
    monkeypatch.setattr(main, "get_historial", lambda: HistorialMemoria())
    with TestClient(app):
        pass
    assert llamadas == [24]


def test_titulo():
    assert titulo_de("  ¿Cuánto\n arroz   hay? ") == "¿Cuánto arroz hay?"
    assert titulo_de("x" * 100) == "x" * 79 + "…"
