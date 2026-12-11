"""INV-39 (H4a) — Panel de usuarios del gerente contra Postgres, con los usuarios de prueba. Crea cuentas
«prueba.inv39.*@inventaio.co» y las borra al terminar, con su auditoría. Correr dentro de un contenedor con la base
(como las demás de integración):
    python -m pytest -m integracion tests/test_admin_integracion.py"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

pytestmark = pytest.mark.integracion

PREFIJO = "prueba.inv39."
LA21, BODEGA = 2, 5


def _borrar_pruebas():
    from core.database import SessionLocal

    with SessionLocal() as db:
        db.execute(text("DELETE FROM app.auditoria_usuarios WHERE id_usuario IN "
                        "(SELECT id FROM app.usuarios WHERE email LIKE :p)"), {"p": f"{PREFIJO}%"})
        db.execute(text("DELETE FROM app.usuarios WHERE email LIKE :p"), {"p": f"{PREFIJO}%"})
        db.commit()


@pytest.fixture(scope="module")
def http():
    from main import app

    try:
        _borrar_pruebas()
    except Exception as exc:                                    # sin Postgres o sin la tabla nueva
        pytest.skip(f"sin bodega o sin app.auditoria_usuarios: {exc}")
    with TestClient(app) as client:
        yield client
    _borrar_pruebas()


def _login(http, email, clave):
    return http.post("/api/auth/login", json={"email": email, "password": clave})


@pytest.fixture(scope="module")
def gerente(http):
    r = _login(http, "gerente@inventaio.co", "admin123")
    if r.status_code != 200:
        pytest.skip("falta el seed de usuarios de prueba")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_ciclo_completo_de_una_cuenta(http, gerente):
    email = f"{PREFIJO}ana@inventaio.co"
    r = http.post("/api/admin/usuarios", headers=gerente,
                  json={"nombre": "Ana  Prueba", "email": email.upper(), "rol": "admin_sucursal", "id_sucursal": LA21})
    assert r.status_code == 201, r.text
    creada, clave = r.json()["usuario"], r.json()["clave"]
    assert (creada["email"], creada["nombre"], creada["sucursal_nombre"]) == (email, "Ana Prueba", "LA 21")
    assert len(clave) == 24

    # Entra con la clave que se mostró una vez, y ve solo lo suyo
    r = _login(http, email, clave)
    assert r.status_code == 200
    token = r.json()["access_token"]
    assert http.get("/api/auth/me", headers=_auth(token)).json()["sucursal_nombre"] == "LA 21"
    assert http.get("/api/admin/usuarios", headers=_auth(token)).status_code == 403

    # El correo repetido no se acepta, sin importar mayúsculas
    assert http.post("/api/admin/usuarios", headers=gerente,
                     json={"nombre": "Otra", "email": email, "rol": "gerente"}).status_code == 409

    # Al pasar a administrador de bodega, la ubicación se ajusta sola
    r = http.patch(f"/api/admin/usuarios/{creada['id']}", headers=gerente, json={"rol": "admin_bodega"})
    assert r.status_code == 200, r.text
    assert (r.json()["rol"], r.json()["id_sucursal"]) == ("admin_bodega", BODEGA)

    # Desactivada: su sesión abierta recibe 403 y no puede volver a entrar
    assert http.post(f"/api/admin/usuarios/{creada['id']}/desactivar", headers=gerente).json()["activo"] is False
    r = http.get("/api/auth/me", headers=_auth(token))
    assert (r.status_code, r.json()["detail"]) == (403, "Cuenta desactivada")
    assert _login(http, email, clave).status_code == 401

    # Activada otra vez, entra; con la clave restablecida, la anterior ya no sirve
    assert http.post(f"/api/admin/usuarios/{creada['id']}/activar", headers=gerente).json()["activo"] is True
    assert _login(http, email, clave).status_code == 200
    r = http.post(f"/api/admin/usuarios/{creada['id']}/restablecer-clave", headers=gerente)
    nueva = r.json()["clave"]
    assert nueva != clave
    assert _login(http, email, clave).status_code == 401
    assert _login(http, email, nueva).status_code == 200

    # La auditoría tiene las cinco acciones, sin claves
    eventos = [e for e in http.get("/api/admin/auditoria", headers=gerente).json()["items"] if e["usuario"] == "Ana Prueba"]
    assert [e["accion"] for e in reversed(eventos)] == ["crear", "editar", "desactivar", "activar", "restablecer_clave"]
    assert eventos[-2]["detalle"]["rol"] == ["admin_sucursal", "admin_bodega"]   # el editar: antes y después
    assert not any(clave in str(e) or nueva in str(e) for e in eventos)


def test_el_gerente_no_se_desactiva_ni_se_cambia_el_rol(http, gerente):
    yo = http.get("/api/auth/me", headers=gerente).json()
    assert http.post(f"/api/admin/usuarios/{yo['id']}/desactivar", headers=gerente).status_code == 409
    assert http.patch(f"/api/admin/usuarios/{yo['id']}", headers=gerente, json={"rol": "admin_bodega"}).status_code == 409
    # Su propio nombre sí lo puede cambiar desde aquí, y vuelve a como estaba
    assert http.patch(f"/api/admin/usuarios/{yo['id']}", headers=gerente, json={"nombre": yo["nombre"]}).status_code == 200


def test_ubicaciones_y_usuarios_inexistentes(http, gerente):
    base = {"nombre": "Beto Prueba", "email": f"{PREFIJO}beto@inventaio.co"}
    assert http.post("/api/admin/usuarios", headers=gerente, json={**base, "rol": "admin_sucursal", "id_sucursal": BODEGA}).status_code == 422
    assert http.post("/api/admin/usuarios", headers=gerente, json={**base, "rol": "gerente", "id_sucursal": LA21}).status_code == 422
    assert http.post("/api/admin/usuarios/999999/desactivar", headers=gerente).status_code == 404
    assert http.patch("/api/admin/usuarios/999999", headers=gerente, json={"nombre": "X"}).status_code == 404
    lista = http.get("/api/admin/usuarios", headers=gerente).json()["items"]
    assert {"gerente@inventaio.co", "bodega@inventaio.co"} <= {u["email"] for u in lista}
