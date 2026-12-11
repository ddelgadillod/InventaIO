"""INV-39 (H4a) — El panel de usuarios es solo del gerente: los demás roles reciben 403 y los cuerpos se validan antes
de tocar la base. Sin Postgres: el usuario es falso y la base no se usa."""
import pytest
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from core.database import get_db
from main import app
from models.usuario import Usuario

RUTAS = [
    ("GET", "/api/admin/usuarios", None),
    ("POST", "/api/admin/usuarios", {"nombre": "Ana", "email": "ana@inventaio.co", "rol": "admin_sucursal", "id_sucursal": 2}),
    ("PATCH", "/api/admin/usuarios/3", {"nombre": "Ana"}),
    ("POST", "/api/admin/usuarios/3/desactivar", None),
    ("POST", "/api/admin/usuarios/3/activar", None),
    ("POST", "/api/admin/usuarios/3/restablecer-clave", None),
    ("GET", "/api/admin/auditoria", None),
]


class SinBase:
    def __getattr__(self, nombre):
        raise AssertionError(f"la base no debía usarse: {nombre}")


@pytest.fixture
def como():
    def entrar(rol):
        app.dependency_overrides[get_current_user] = lambda: Usuario(id=3, email="x@inventaio.co", nombre="X", rol=rol,
                                                                     id_sucursal=None, activo=True)
        app.dependency_overrides[get_db] = lambda: SinBase()
        return TestClient(app)
    yield entrar
    app.dependency_overrides.clear()


@pytest.mark.parametrize("rol", ["admin_sucursal", "admin_bodega"])
@pytest.mark.parametrize("metodo, ruta, cuerpo", RUTAS)
def test_otro_rol_recibe_403(como, rol, metodo, ruta, cuerpo):
    r = como(rol).request(metodo, ruta, json=cuerpo)
    assert r.status_code == 403, r.text


@pytest.mark.parametrize("metodo, ruta, cuerpo", RUTAS)
def test_sin_sesion_recibe_403(metodo, ruta, cuerpo):
    app.dependency_overrides.clear()
    assert TestClient(app).request(metodo, ruta, json=cuerpo).status_code == 403


@pytest.mark.parametrize("cuerpo", [
    {"nombre": "Ana", "email": "no-es-correo", "rol": "admin_sucursal", "id_sucursal": 2},
    {"nombre": "Ana", "email": "ana@inventaio.co", "rol": "cajero"},
    {"nombre": "   ", "email": "ana@inventaio.co", "rol": "gerente"},
    {"nombre": "Ana", "email": "ana@inventaio.co", "rol": "gerente", "password_hash": "x"},   # campo de más
    {"nombre": "Ana", "email": "ana@inventaio.co", "rol": "gerente", "activo": False},
])
def test_crear_valida_el_cuerpo_antes_de_la_base(como, cuerpo):
    assert como("gerente").post("/api/admin/usuarios", json=cuerpo).status_code == 422


@pytest.mark.parametrize("cuerpo", [{"activo": False}, {"password": "x"}, {"rol": "jefe"}, {"email": "malo"}])
def test_editar_no_acepta_otros_campos(como, cuerpo):
    assert como("gerente").patch("/api/admin/usuarios/3", json=cuerpo).status_code == 422
