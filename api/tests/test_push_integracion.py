"""INV-71 — Las suscripciones push contra Postgres (push.repositorio.SuscripcionesPostgres) y el conteo del resumen
diario con la bodega real. Crea cuentas «prueba.inv71.*@inventaio.co» y las borra al terminar, con sus suscripciones.
Correr dentro de un contenedor con la base (como las demás de integración):
    python -m pytest -m integracion tests/test_push_integracion.py"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

pytestmark = pytest.mark.integracion

PREFIJO = "prueba.inv71."
FCM = "https://fcm.googleapis.com/fcm/send/prueba-inv71-"


def _borrar_pruebas(db):
    db.execute(text("DELETE FROM app.suscripciones_push WHERE endpoint LIKE :e"), {"e": f"{FCM}%"})
    db.execute(text("DELETE FROM app.usuarios WHERE email LIKE :p"), {"p": f"{PREFIJO}%"})
    db.commit()


@pytest.fixture(scope="module")
def entorno():
    from core.database import SessionLocal
    from push.repositorio import SuscripcionesPostgres

    try:
        with SessionLocal() as db:
            _borrar_pruebas(db)
            ids = [db.execute(text("INSERT INTO app.usuarios (email, password_hash, nombre, rol) "
                                   "VALUES (:e, 'x', :n, 'admin_bodega') RETURNING id"),
                              {"e": f"{PREFIJO}{n}@inventaio.co", "n": f"Prueba {n}"}).scalar() for n in ("a", "b")]
            db.commit()
    except Exception as exc:                                    # sin Postgres o sin la tabla nueva
        pytest.skip(f"sin base o sin app.suscripciones_push: {exc}")
    yield SuscripcionesPostgres(SessionLocal), ids, SessionLocal
    with SessionLocal() as db:
        _borrar_pruebas(db)


def test_guardar_contar_y_reasignar(entorno):
    repo, (a, b), _ = entorno
    repo.guardar(a, f"{FCM}1", "p1", "a1")
    repo.guardar(a, f"{FCM}1", "p1-nueva", "a1-nueva")              # la misma dirección: se actualiza
    repo.guardar(a, f"{FCM}2", "p2", "a2")
    assert (repo.contar(a), repo.contar(b)) == (2, 0)
    assert {s["endpoint"]: s["p256dh"] for s in repo.de_usuarios([a])} == {f"{FCM}1": "p1-nueva", f"{FCM}2": "p2"}

    repo.guardar(b, f"{FCM}2", "p2b", "a2b")                         # otra persona en el mismo navegador
    assert (repo.contar(a), repo.contar(b)) == (1, 1)
    assert {a, b} <= set(repo.usuarios_suscritos())

    assert repo.borrar(a, f"{FCM}2") is False                        # ya no es suya
    assert repo.borrar(b, f"{FCM}2") is True and repo.contar(b) == 0


def test_inactivos_marcar_y_quitar(entorno):
    repo, (a, b), sesiones = entorno
    repo.guardar(b, f"{FCM}3", "p3", "a3")
    (sub,) = repo.de_usuarios([b])
    repo.marcar_envio([sub["id"]])
    with sesiones() as db:
        assert db.execute(text("SELECT ultimo_envio IS NOT NULL FROM app.suscripciones_push WHERE id = :i"),
                          {"i": sub["id"]}).scalar()
        db.execute(text("UPDATE app.usuarios SET activo = false WHERE id = :i"), {"i": b})
        db.commit()
    try:
        assert repo.de_usuarios([b]) == [] and b not in repo.usuarios_suscritos()
    finally:
        with sesiones() as db:
            db.execute(text("UPDATE app.usuarios SET activo = true WHERE id = :i"), {"i": b})
            db.commit()
    repo.quitar([sub["id"]])
    assert repo.contar(b) == 0
    repo.quitar([])
    repo.marcar_envio([])


def test_borrar_un_usuario_no_deja_suscripciones_huerfanas(entorno):
    """La clave foránea impide borrar la cuenta con suscripciones: la desactivación es la vía (INV-39)."""
    from sqlalchemy.exc import IntegrityError

    repo, (a, _), sesiones = entorno
    repo.guardar(a, f"{FCM}4", "p4", "a4")
    with sesiones() as db, pytest.raises(IntegrityError):
        db.execute(text("DELETE FROM app.usuarios WHERE id = :i"), {"i": a})
        db.commit()


def test_el_conteo_del_resumen_es_el_de_alertas():
    """El resumen cuenta las mismas alertas críticas que GET /api/alertas/resumen, con el alcance de cada rol."""
    from core.database import SessionLocal
    from main import app
    from models.usuario import Usuario
    from push.resumen import contar_criticas

    with TestClient(app) as http, SessionLocal() as db:
        for email in ("gerente@inventaio.co", "admin.norte@inventaio.co"):
            r = http.post("/api/auth/login", json={"email": email, "password": "admin123"})
            if r.status_code != 200:
                pytest.skip("falta el seed de usuarios de prueba")
            resumen = http.get("/api/alertas/resumen", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
            if resumen.status_code != 200:
                pytest.skip(f"sin bodega para las alertas: {resumen.status_code}")
            usuario = db.query(Usuario).filter(Usuario.email == email).one()
            assert contar_criticas(db, usuario) == resumen.json()["global_"]["critica"]
