"""INV-39 (H2, «Mi cuenta») — PATCH /api/auth/me: la persona cambia solo su nombre; el correo, el rol y la sucursal
los cambia el gerente. Sin Postgres: la sesión y el usuario son falsos."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from core.database import get_db
from main import app
from models.usuario import Usuario


class SesionFalsa:
    def __init__(self, sucursales):
        self.sucursales = sucursales
        self.commits = 0

    def execute(self, _sql, params):
        nombre = self.sucursales.get(params["id"])
        return type("Fila", (), {"fetchone": lambda _self: (nombre,) if nombre else None})()

    def commit(self):
        self.commits += 1


@pytest.fixture
def contexto():
    usuario = Usuario(id=3, email="admin.norte@inventaio.co", nombre="Andrés Rivera", rol="admin_sucursal",
                      id_sucursal=2, activo=True, password_hash="x", created_at=datetime(2026, 12, 10, 18, 0))
    sesion = SesionFalsa({2: "LA 21"})
    app.dependency_overrides[get_db] = lambda: sesion
    app.dependency_overrides[get_current_user] = lambda: usuario
    try:
        yield TestClient(app), usuario, sesion
    finally:
        app.dependency_overrides.clear()


def test_cambia_el_nombre_y_devuelve_el_perfil(contexto):
    http, usuario, sesion = contexto
    r = http.patch("/api/auth/me", json={"nombre": "  Andrés   Rivera  Díaz "})
    assert r.status_code == 200
    perfil = r.json()
    assert perfil["nombre"] == "Andrés Rivera Díaz"      # sin espacios de sobra
    assert perfil["sucursal_nombre"] == "LA 21"
    assert (perfil["email"], perfil["rol"]) == ("admin.norte@inventaio.co", "admin_sucursal")
    assert usuario.nombre == "Andrés Rivera Díaz"
    assert sesion.commits == 1


@pytest.mark.parametrize("cuerpo", [
    {"nombre": "   "},
    {"nombre": ""},
    {"nombre": "x" * 101},
    {},
])
def test_un_nombre_vacio_o_largo_da_422(contexto, cuerpo):
    http, usuario, sesion = contexto
    assert http.patch("/api/auth/me", json=cuerpo).status_code == 422
    assert usuario.nombre == "Andrés Rivera" and sesion.commits == 0


@pytest.mark.parametrize("campo, valor", [
    ("email", "otra@inventaio.co"),
    ("rol", "gerente"),
    ("id_sucursal", 1),
    ("activo", False),
])
def test_no_cambia_el_correo_el_rol_ni_la_sucursal(contexto, campo, valor):
    http, usuario, sesion = contexto
    r = http.patch("/api/auth/me", json={"nombre": "Andrés", campo: valor})
    assert r.status_code == 422
    assert (usuario.nombre, usuario.email, usuario.rol, usuario.id_sucursal) == (
        "Andrés Rivera", "admin.norte@inventaio.co", "admin_sucursal", 2)
    assert sesion.commits == 0


def test_sin_sesion_da_401_o_403():
    app.dependency_overrides.clear()
    r = TestClient(app).patch("/api/auth/me", json={"nombre": "Alguien"})
    assert r.status_code in (401, 403)
