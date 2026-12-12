"""INV-39 (H4b) — Recordatorios y notificaciones sin Postgres: quién puede enviar y qué cuerpos se aceptan."""
import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from core.database import get_db
from main import app
from models.usuario import Usuario

BASE = {"titulo": "Revisar stock", "mensaje": "Antes del cierre, por favor."}


class SinBase:
    def __getattr__(self, nombre):
        raise AssertionError(f"la base no debía usarse: {nombre}")


@pytest.fixture
def como():
    def entrar(rol):
        app.dependency_overrides[get_current_user] = lambda: Usuario(id=3, email="x@inventaio.co", nombre="X", rol=rol,
                                                                     id_sucursal=2, activo=True)
        app.dependency_overrides[get_db] = lambda: SinBase()
        return TestClient(app)
    yield entrar
    app.dependency_overrides.clear()


@pytest.mark.parametrize("rol", ["admin_sucursal", "admin_bodega"])
def test_solo_el_gerente_envia_recordatorios(como, rol):
    r = como(rol).post("/api/admin/recordatorios", json={**BASE, "para": "todos"})
    assert r.status_code == 403


@pytest.mark.parametrize("cuerpo", [
    {"para": "usuario"},                                   # falta la persona
    {"para": "usuario", "id_usuario": 3, "id_sucursal": 2},
    {"para": "sucursal"},                                  # falta la ubicación
    {"para": "todos", "id_usuario": 3},
    {"para": "grupo"},
    {"para": "todos", "enlace": "https://otro-sitio.com"},  # solo páginas de la aplicación
    {"para": "todos", "enlace": "/usuarios"},
    {"para": "todos", "titulo": "   "},
    {"para": "todos", "mensaje": "x" * 1001},
    {"para": "todos", "prioridad": "alta"},                # campo de más
])
def test_cuerpos_que_no_se_aceptan(como, cuerpo):
    assert como("gerente").post("/api/admin/recordatorios", json={**BASE, **cuerpo}).status_code == 422


@pytest.mark.parametrize("metodo, ruta", [("GET", "/api/notificaciones"), ("POST", "/api/notificaciones/1/leida"),
                                          ("POST", "/api/notificaciones/leidas"), ("POST", "/api/admin/recordatorios")])
def test_sin_sesion_da_403(metodo, ruta):
    app.dependency_overrides.clear()
    assert TestClient(app).request(metodo, ruta, json={**BASE, "para": "todos"}).status_code == 403
