"""INV-37 — El historial de Vera contra Postgres (historial.repositorio.HistorialPostgres): las consultas reales del
consentimiento, el guardado, la lista, el aislamiento, la revocación y el borrado por plazo. Crea cuentas
«prueba.inv37.*@inventaio.co» y las borra al terminar, con sus conversaciones y decisiones. Correr dentro de un
contenedor con la base (como las demás de integración):
    python -m pytest -m integracion tests/test_historial_integracion.py"""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.integracion

PREFIJO = "prueba.inv37."


def _borrar_pruebas(db):
    usuarios = "SELECT id FROM app.usuarios WHERE email LIKE :p"
    db.execute(text(f"DELETE FROM app.conversaciones WHERE id_usuario IN ({usuarios})"), {"p": f"{PREFIJO}%"})
    db.execute(text(f"DELETE FROM app.consentimientos WHERE id_usuario IN ({usuarios})"), {"p": f"{PREFIJO}%"})
    db.execute(text("DELETE FROM app.usuarios WHERE email LIKE :p"), {"p": f"{PREFIJO}%"})
    db.commit()


@pytest.fixture(scope="module")
def entorno():
    from core.database import SessionLocal
    from historial.repositorio import HistorialPostgres

    try:
        with SessionLocal() as db:
            _borrar_pruebas(db)
            ids = [db.execute(text("INSERT INTO app.usuarios (email, password_hash, nombre, rol) "
                                   "VALUES (:e, 'x', :n, 'admin_bodega') RETURNING id"),
                              {"e": f"{PREFIJO}{n}@inventaio.co", "n": f"Prueba {n}"}).scalar() for n in ("a", "b")]
            db.commit()
    except Exception as exc:                                    # sin Postgres o sin las tablas nuevas
        pytest.skip(f"sin base o sin las tablas del historial: {exc}")
    yield HistorialPostgres(SessionLocal, retencion_dias=90), ids, SessionLocal
    with SessionLocal() as db:
        _borrar_pruebas(db)


def test_consentimiento_guardado_y_aislamiento(entorno):
    h, (a, b), _ = entorno
    assert h.consentimiento(a) is None and not h.acepto(a)
    vigente, borradas = h.registrar_consentimiento(a, True, "2026-12-12")
    assert vigente["aceptado"] and vigente["version_aviso"] == "2026-12-12" and borradas == 0 and h.acepto(a)

    id_ = uuid.uuid4()
    h.guardar_turno(a, id_, "¿Cuánto arroz hay?", "Hay 312 unidades.", [{"forma": "tabla", "filas": [[1]]}], False)
    h.guardar_turno(a, id_, "¿Y en LA 21?", "Hay 80.", [], True)
    lista = h.listar(a)
    assert [(c["id"], c["titulo"], c["mensajes"]) for c in lista] == [(id_, "¿Cuánto arroz hay?", 4)]
    detalle = h.mensajes(a, id_)
    assert [m["rol"] for m in detalle["mensajes"]] == ["usuario", "agente", "usuario", "agente"]
    assert detalle["mensajes"][1]["bloques"] == [{"forma": "tabla", "filas": [[1]]}]
    assert detalle["mensajes"][3]["respaldo"] is True and detalle["mensajes"][3]["bloques"] == []
    assert detalle["mensajes"][0]["creado_en"].tzinfo is not None

    # lo ajeno no existe para el otro usuario
    assert h.es_suya(a, id_) and not h.es_suya(b, id_)
    assert h.listar(b) == [] and h.mensajes(b, id_) is None and h.borrar(b, id_) is False
    with pytest.raises(PermissionError):
        h.guardar_turno(b, id_, "¿Me dejas escribir aquí?", "No.", [], False)
    assert len(h.mensajes(a, id_)["mensajes"]) == 4


def test_revocar_borra_y_queda_registrado(entorno):
    h, (a, _b), sesiones = entorno
    h.registrar_consentimiento(a, True, "2026-12-12")
    for _ in range(2):
        h.guardar_turno(a, uuid.uuid4(), "Pregunta", "Respuesta", [], False)
    vigente, borradas = h.registrar_consentimiento(a, False, "2026-12-12")
    assert vigente["aceptado"] is False and borradas >= 2 and h.listar(a) == []
    with sesiones() as db:
        decisiones = db.execute(text("SELECT aceptado FROM app.consentimientos WHERE id_usuario = :u ORDER BY id"),
                                {"u": a}).scalars().all()
    assert decisiones[-2:] == [True, False]


def test_borrar_una_y_todas(entorno):
    h, (_a, b), _ = entorno
    una, dos = uuid.uuid4(), uuid.uuid4()
    h.guardar_turno(b, una, "Uno", "R", [], False)
    h.guardar_turno(b, dos, "Dos", "R", [], False)
    assert h.borrar(b, una) and h.mensajes(b, una) is None
    assert h.borrar_todas(b) == 1 and h.listar(b) == []


def test_borrado_por_plazo(entorno):
    h, (a, _b), sesiones = entorno
    sola_vieja, mixta = uuid.uuid4(), uuid.uuid4()
    h.guardar_turno(a, sola_vieja, "Vieja", "R", [], False)
    h.guardar_turno(a, mixta, "Mixta", "R", [], False)
    h.guardar_turno(a, mixta, "Reciente", "R", [], False)
    hace_91 = datetime.now(UTC) - timedelta(days=91)
    with sesiones() as db:
        db.execute(text("UPDATE app.mensajes_chat SET creado_en = :f WHERE id_conversacion = :c"),
                   {"f": hace_91, "c": sola_vieja})
        db.execute(text("UPDATE app.mensajes_chat SET creado_en = :f WHERE id IN (SELECT id FROM app.mensajes_chat "
                        "WHERE id_conversacion = :c ORDER BY id LIMIT 2)"), {"f": hace_91, "c": mixta})
        db.commit()
    # antes del borrado, lo vencido ya no se muestra
    assert [c["id"] for c in h.listar(a)] == [mixta] and h.mensajes(a, sola_vieja) is None
    assert [m["texto"] for m in h.mensajes(a, mixta)["mensajes"]] == ["Reciente", "R"]
    mensajes, conversaciones = h.borrar_vencidos()
    assert mensajes >= 4 and conversaciones >= 1
    assert not h.es_suya(a, sola_vieja) and len(h.mensajes(a, mixta)["mensajes"]) == 2
