"""INV-39 (H4b) — Recordatorios del gerente y notificaciones contra Postgres, con los usuarios de prueba. Borra al
terminar las notificaciones que crea (las de título «Prueba INV-39 …»). Correr en un contenedor con la base:
    python -m pytest -m integracion tests/test_recordatorios_integracion.py"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

pytestmark = pytest.mark.integracion

PRUEBA = "Prueba INV-39"
LA21 = 2


def _borrar():
    from core.database import SessionLocal

    with SessionLocal() as db:
        db.execute(text("DELETE FROM app.notificaciones WHERE titulo LIKE :t"), {"t": f"{PRUEBA}%"})
        db.commit()


@pytest.fixture(scope="module")
def http():
    from main import app

    try:
        _borrar()
    except Exception as exc:
        pytest.skip(f"sin bodega o sin app.notificaciones: {exc}")
    with TestClient(app) as client:
        yield client
    _borrar()


@pytest.fixture(scope="module")
def tok(http):
    def token(email):
        r = http.post("/api/auth/login", json={"email": email, "password": "admin123"})
        if r.status_code != 200:
            pytest.skip("falta el seed de usuarios de prueba")
        return {"Authorization": f"Bearer {r.json()['access_token']}"}
    return {"gerente": token("gerente@inventaio.co"), "norte": token("admin.norte@inventaio.co"),
            "sur": token("admin.sur@inventaio.co")}


def _mias(http, auth):
    datos = http.get("/api/notificaciones", headers=auth).json()
    return [n for n in datos["items"] if n["titulo"].startswith(PRUEBA)], datos["no_leidas"]


def test_a_una_persona_le_llega_solo_a_ella(http, tok):
    yo = http.get("/api/auth/me", headers=tok["norte"]).json()
    antes = _mias(http, tok["norte"])[1]
    r = http.post("/api/admin/recordatorios", headers=tok["gerente"], json={
        "para": "usuario", "id_usuario": yo["id"], "titulo": f"{PRUEBA} persona", "mensaje": "Revisa las críticas.",
        "enlace": "/alertas"})
    assert (r.status_code, r.json()) == (201, {"enviados": 1})
    mias, no_leidas = _mias(http, tok["norte"])
    assert no_leidas == antes + 1
    nota = next(n for n in mias if n["titulo"] == f"{PRUEBA} persona")
    assert (nota["enlace"], nota["remitente"], nota["leida"]) == ("/alertas", "Carlos Martínez", False)
    assert not _mias(http, tok["sur"])[0]                                        # a otra persona no le llega
    # Otra persona no la puede marcar: 404, como si no existiera
    assert http.post(f"/api/notificaciones/{nota['id']}/leida", headers=tok["sur"]).status_code == 404
    assert http.post(f"/api/notificaciones/{nota['id']}/leida", headers=tok["norte"]).json() == {"marcadas": 1}
    assert http.post(f"/api/notificaciones/{nota['id']}/leida", headers=tok["norte"]).json() == {"marcadas": 0}
    assert _mias(http, tok["norte"])[1] == antes


def test_a_una_ubicacion_y_a_todos(http, tok):
    r = http.post("/api/admin/recordatorios", headers=tok["gerente"],
                  json={"para": "sucursal", "id_sucursal": LA21, "titulo": f"{PRUEBA} sucursal", "mensaje": "Inventario."})
    assert r.json()["enviados"] >= 1
    assert any(n["titulo"] == f"{PRUEBA} sucursal" for n in _mias(http, tok["norte"])[0])
    assert not any(n["titulo"] == f"{PRUEBA} sucursal" for n in _mias(http, tok["sur"])[0])

    activos = [u for u in http.get("/api/admin/usuarios", headers=tok["gerente"]).json()["items"] if u["activo"]]
    r = http.post("/api/admin/recordatorios", headers=tok["gerente"],
                  json={"para": "todos", "titulo": f"{PRUEBA} todos", "mensaje": "Cierre de mes."})
    assert r.json()["enviados"] == len(activos) - 1                              # menos quien envía
    assert not any(n["titulo"] == f"{PRUEBA} todos" for n in _mias(http, tok["gerente"])[0])
    assert http.post("/api/notificaciones/leidas", headers=tok["sur"]).json()["marcadas"] >= 1
    assert _mias(http, tok["sur"])[1] == 0


def test_destinos_que_no_existen(http, tok):
    base = {"titulo": f"{PRUEBA} error", "mensaje": "x"}
    assert http.post("/api/admin/recordatorios", headers=tok["gerente"], json={**base, "para": "usuario", "id_usuario": 999999}).status_code == 404
    assert http.post("/api/admin/recordatorios", headers=tok["gerente"], json={**base, "para": "sucursal", "id_sucursal": 999}).status_code == 422
