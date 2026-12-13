"""INV-71 — Notificaciones push sin Postgres ni internet: el cifrado y la firma (un navegador de mentira descifra lo que
envía el emisor), los servicios permitidos, las rutas de suscripción, el push del recordatorio y el resumen diario."""
import json
import logging
import time
from datetime import datetime
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from core.database import get_db
from main import app
from models.usuario import Usuario
from push import resumen, servicio
from push.claves import b64url, cargar_clave, de_b64url, nueva_clave
from push.envio import EmisorPush, Envio, servicio_permitido
from push.router import get_suscripciones
from tests.push_memoria import Navegador, SuscripcionesMemoria

DATOS = {"titulo": "Revisar stock", "cuerpo": "Antes del cierre", "enlace": "/alertas", "etiqueta": "recordatorio"}


def _usuario(id_, rol="admin_bodega", id_sucursal=None):
    return Usuario(id=id_, email=f"u{id_}@inventaio.co", nombre=f"U{id_}", rol=rol, id_sucursal=id_sucursal,
                   activo=True)


def _emisor(responder=lambda request: httpx.Response(201), recibidas=None):
    def manejar(request):
        if recibidas is not None:
            recibidas.append(request)
        return responder(request)
    return EmisorPush(nueva_clave(), "mailto:soporte@inventaio.co", transporte=httpx.MockTransport(manejar))


def _suscripcion(navegador, id_=1, id_usuario=1):
    return {"id": id_, "id_usuario": id_usuario, "endpoint": navegador.endpoint, **navegador.suscripcion["keys"]}


# ── Claves, cifrado y firma ──────────────────────────

def test_el_navegador_descifra_y_la_firma_es_valida():
    navegador, recibidas = Navegador(), []
    emisor = _emisor(recibidas=recibidas)
    envio = emisor.enviar(_suscripcion(navegador), DATOS)
    assert envio == Envio(201, False) and envio.entregado

    (peticion,) = recibidas
    assert str(peticion.url) == navegador.endpoint
    assert peticion.headers["Content-Encoding"] == "aes128gcm" and peticion.headers["TTL"] == "43200"
    assert json.loads(navegador.descifrar(peticion.content)) == DATOS
    assert b"Revisar stock" not in peticion.content                 # viaja cifrado

    esquema, valores = peticion.headers["Authorization"].split(" ", 1)
    campos = dict(v.split("=", 1) for v in valores.split(","))
    assert esquema == "vapid" and campos["k"] == emisor.publica
    publica = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), de_b64url(campos["k"]))
    reclamos = jwt.decode(campos["t"], publica, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert reclamos["sub"] == "mailto:soporte@inventaio.co"
    assert time.time() < reclamos["exp"] <= time.time() + 24 * 3600


def test_cada_envio_cifra_distinto():
    navegador, recibidas = Navegador(), []
    emisor = _emisor(recibidas=recibidas)
    emisor.enviar(_suscripcion(navegador), DATOS)
    emisor.enviar(_suscripcion(navegador), DATOS)
    assert recibidas[0].content != recibidas[1].content
    assert navegador.descifrar(recibidas[0].content) == navegador.descifrar(recibidas[1].content)


@pytest.mark.parametrize("texto", ["", "no-es-una-clave", b64url(b"\x00" * 40)])
def test_clave_privada_invalida(texto):
    with pytest.raises(ValueError):
        cargar_clave(texto)


def test_la_clave_debe_ser_p256():
    from cryptography.hazmat.primitives import serialization

    otra = ec.generate_private_key(ec.SECP384R1()).private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    with pytest.raises(ValueError, match="P-256"):
        cargar_clave(b64url(otra))


@pytest.mark.parametrize("endpoint, permitido", [
    ("https://fcm.googleapis.com/fcm/send/abc", True),
    ("https://updates.push.services.mozilla.com/wpush/v2/abc", True),
    ("https://web.push.apple.com/QGx", True),
    ("https://wns2-par02p.notify.windows.com/w/?token=abc", True),
    ("http://fcm.googleapis.com/fcm/send/abc", False),             # sin https
    ("https://fcm.googleapis.com.otro.com/abc", False),
    ("https://otrofcm.googleapis.com/abc", False),
    ("https://fcm.googleapis.com@otro.com/abc", False),
    ("https://169.254.169.254/latest/meta-data", False),            # la metadata de la máquina
    ("https://localhost:8000/api/health", False),
    ("https://inventaio-api:8000/api/health", False),
    ("", False),
    ("no es una dirección", False),
])
def test_solo_servicios_de_push_conocidos(endpoint, permitido):
    assert servicio_permitido(endpoint) is permitido


def test_a_un_servicio_no_permitido_no_se_envia():
    recibidas = []
    envio = _emisor(recibidas=recibidas).enviar({"endpoint": "https://169.254.169.254/x", "p256dh": "a", "auth": "b"},
                                               DATOS)
    assert envio == Envio(None, True) and recibidas == []


def test_claves_del_navegador_invalidas():
    recibidas = []
    envio = _emisor(recibidas=recibidas).enviar(
        {"endpoint": "https://fcm.googleapis.com/fcm/send/x", "p256dh": "AAAA", "auth": "BBBB"}, DATOS)
    assert envio == Envio(None, True) and recibidas == []


@pytest.mark.parametrize("codigo, entregado, vencida", [
    (201, True, False), (200, True, False), (404, False, True), (410, False, True), (429, False, False),
    (500, False, False), (413, False, False)])
def test_respuestas_del_servicio(codigo, entregado, vencida):
    envio = _emisor(lambda r: httpx.Response(codigo)).enviar(_suscripcion(Navegador()), DATOS)
    assert (envio.codigo, envio.entregado, envio.vencida) == (codigo, entregado, vencida)


def test_sin_conexion_con_el_servicio():
    def caido(request):
        raise httpx.ConnectError("sin red", request=request)
    assert _emisor(caido).enviar(_suscripcion(Navegador()), DATOS) == Envio(None, False)


# ── Qué se envía ─────────────────────────────────────

def test_textos_del_resumen():
    assert servicio.datos_resumen(1, "la Bodega Central")["cuerpo"] == "Tienes 1 alerta crítica en la Bodega Central"
    d = servicio.datos_resumen(1234, "todas las ubicaciones")
    assert d == {"titulo": "InventAI/o", "cuerpo": "Tienes 1.234 alertas críticas en todas las ubicaciones",
                 "enlace": "/alertas", "etiqueta": "resumen-alertas"}


def test_recordatorio_recortado():
    d = servicio.datos_recordatorio("Inventario", "  revisar\n el   arroz " + "x" * 300, None)
    assert d["enlace"] == "/" and d["etiqueta"] == "recordatorio" and d["titulo"] == "Inventario"
    assert len(d["cuerpo"]) == 180 and d["cuerpo"].startswith("revisar el arroz x") and d["cuerpo"].endswith("…")
    assert servicio.datos_recordatorio("T", "corto", "/alertas")["cuerpo"] == "corto"


class EmisorFalso:
    def __init__(self, respuestas=None):
        self.respuestas, self.enviados = respuestas or {}, []

    def enviar(self, suscripcion, datos):
        self.enviados.append((suscripcion["id_usuario"], suscripcion["endpoint"], datos))
        return self.respuestas.get(suscripcion["endpoint"], Envio(201, False))


def test_notificar_cuenta_marca_y_borra_las_vencidas(caplog):
    repo = SuscripcionesMemoria(inactivos={9})
    for id_usuario, endpoint in [(1, "https://fcm.googleapis.com/a"), (1, "https://fcm.googleapis.com/b"),
                                 (2, "https://fcm.googleapis.com/c"), (3, "https://fcm.googleapis.com/d"),
                                 (9, "https://fcm.googleapis.com/e")]:
        repo.guardar(id_usuario, endpoint, "p", "a")
    emisor = EmisorFalso({"https://fcm.googleapis.com/b": Envio(410, True),
                          "https://fcm.googleapis.com/c": Envio(None, False)})
    with caplog.at_level(logging.INFO, logger="inventaio.push"):
        conteo = servicio.notificar(repo, emisor, [1, 2, 9], DATOS, "recordatorio")
    assert conteo == {"enviadas": 1, "vencidas": 1, "fallidas": 1}
    assert {e[1] for e in emisor.enviados} == {"https://fcm.googleapis.com/a", "https://fcm.googleapis.com/b",
                                               "https://fcm.googleapis.com/c"}     # ni el 3 ni el inactivo
    assert repo.marcadas == [1]
    assert [f["endpoint"] for f in repo.filas] == ["https://fcm.googleapis.com/a", "https://fcm.googleapis.com/c",
                                                   "https://fcm.googleapis.com/d", "https://fcm.googleapis.com/e"]
    assert "1 enviadas, 1 vencidas borradas, 1 fallidas" in caplog.text
    assert "Revisar stock" not in caplog.text and "fcm.googleapis.com" not in caplog.text


@pytest.fixture
def ajustes(monkeypatch):
    def poner(**valores):
        base = {"VAPID_CLAVE_PRIVADA": "", "VAPID_CONTACTO": "", "DOMINIO": "", "PUSH_TTL_S": 60, "PUSH_TIMEOUT_S": 1}
        monkeypatch.setattr(servicio, "get_settings", lambda: SimpleNamespace(**{**base, **valores}))
        servicio.get_emisor.cache_clear()
        return servicio.get_emisor()
    yield poner
    servicio.get_emisor.cache_clear()


def test_emisor_segun_la_configuracion(ajustes):
    assert ajustes() is None
    assert ajustes(VAPID_CLAVE_PRIVADA="no-sirve") is None
    emisor = ajustes(VAPID_CLAVE_PRIVADA=nueva_clave(), DOMINIO="inventaio.example.com")
    assert emisor.contacto == "https://inventaio.example.com" and emisor.ttl_s == 60
    assert ajustes(VAPID_CLAVE_PRIVADA=nueva_clave(), VAPID_CONTACTO="mailto:a@b.co").contacto == "mailto:a@b.co"


# ── Rutas de suscripción ─────────────────────────────

@pytest.fixture
def api():
    repo = SuscripcionesMemoria()
    estado = {"emisor": _emisor()}

    def entrar(id_usuario=3, rol="admin_sucursal", con_push=True):
        app.dependency_overrides[get_current_user] = lambda: _usuario(id_usuario, rol, 2)
        app.dependency_overrides[servicio.get_emisor] = lambda: estado["emisor"] if con_push else None
        app.dependency_overrides[get_suscripciones] = lambda: repo
        return TestClient(app)
    entrar.repo, entrar.emisor = repo, estado["emisor"]
    yield entrar
    app.dependency_overrides.clear()


@pytest.mark.parametrize("rol", ["gerente", "admin_bodega", "admin_sucursal"])
def test_los_tres_roles_se_suscriben(api, rol):
    http, navegador = api(rol=rol), Navegador()
    assert http.get("/api/push/clave").json() == {"clave_publica": api.emisor.publica}
    assert http.get("/api/push/suscripciones").json() == {"dispositivos": 0}
    r = http.post("/api/push/suscripciones", json={**navegador.suscripcion, "expirationTime": None})
    assert r.status_code == 201 and r.json() == {"dispositivos": 1}


def test_suscripciones_por_dispositivo_y_baja(api):
    celular, portatil = Navegador(), Navegador("https://updates.push.services.mozilla.com/wpush/v2/xyz")
    http = api(id_usuario=3)
    http.post("/api/push/suscripciones", json=celular.suscripcion)
    assert http.post("/api/push/suscripciones", json=celular.suscripcion).json() == {"dispositivos": 1}  # la misma
    assert http.post("/api/push/suscripciones", json=portatil.suscripcion).json() == {"dispositivos": 2}

    otro = api(id_usuario=4)                                       # otra persona no borra la mía
    assert otro.request("DELETE", "/api/push/suscripciones", json={"endpoint": celular.endpoint}).status_code == 204
    assert api.repo.contar(3) == 2

    http = api(id_usuario=3)
    r = http.request("DELETE", "/api/push/suscripciones", json={"endpoint": celular.endpoint})
    assert r.status_code == 204 and r.content == b""
    assert http.get("/api/push/suscripciones").json() == {"dispositivos": 1}


def test_el_mismo_navegador_pasa_a_quien_se_suscribe(api):
    navegador = Navegador()
    api(id_usuario=3).post("/api/push/suscripciones", json=navegador.suscripcion)
    api(id_usuario=4).post("/api/push/suscripciones", json=navegador.suscripcion)
    assert (api.repo.contar(3), api.repo.contar(4)) == (0, 1)


@pytest.mark.parametrize("cambio", [
    {"endpoint": "https://169.254.169.254/latest"},
    {"endpoint": "http://fcm.googleapis.com/fcm/send/x"},
    {"endpoint": "https://fcm.googleapis.com/" + "x" * 1000},
    {"keys": {"p256dh": "a"}},
    {"keys": {"p256dh": "", "auth": "b"}},
    {"otro": 1},
])
def test_suscripciones_que_no_se_aceptan(api, cambio):
    cuerpo = {**Navegador().suscripcion, **cambio}
    assert api().post("/api/push/suscripciones", json=cuerpo).status_code == 422
    assert api.repo.filas == []


def test_sin_clave_vapid_no_hay_push(api):
    http = api(con_push=False)
    assert http.get("/api/push/clave").status_code == 503
    r = http.post("/api/push/suscripciones", json=Navegador().suscripcion)
    assert r.status_code == 503 and "no están configuradas" in r.json()["detail"]
    assert http.get("/api/push/suscripciones").json() == {"dispositivos": 0}


@pytest.mark.parametrize("metodo", ["GET", "POST", "DELETE"])
def test_sin_sesion_da_403(metodo):
    app.dependency_overrides.clear()
    ruta = "/api/push/clave" if metodo == "GET" else "/api/push/suscripciones"
    assert TestClient(app).request(metodo, ruta, json={"endpoint": "x"}).status_code == 403


# ── El recordatorio del gerente también va por push ──

class BaseFalsa:
    def __init__(self):
        self.agregadas, self.confirmada = [], False

    def add_all(self, filas):
        self.agregadas += filas

    def commit(self):
        self.confirmada = True


def test_el_recordatorio_se_envia_por_push_en_segundo_plano(monkeypatch):
    from admin import recordatorios

    base, llamadas = BaseFalsa(), []
    monkeypatch.setattr(recordatorios, "destinatarios", lambda db, body, gerente: [_usuario(4), _usuario(5)])
    monkeypatch.setattr(recordatorios, "notificar_recordatorio",
                        lambda *args: llamadas.append((base.confirmada, *args)))
    app.dependency_overrides[get_current_user] = lambda: _usuario(1, "gerente")
    app.dependency_overrides[get_db] = lambda: base
    try:
        r = TestClient(app).post("/api/admin/recordatorios", json={
            "titulo": "Conteo", "mensaje": "Contar el arroz hoy", "para": "todos", "enlace": "/inventario"})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 201 and r.json() == {"enviados": 2}
    assert len(base.agregadas) == 2
    assert llamadas == [(True, [4, 5], "Conteo", "Contar el arroz hoy", "/inventario")]   # después de guardar


def test_si_el_push_falla_el_recordatorio_sigue(monkeypatch, caplog):
    import push.repositorio

    class Rota:
        def __init__(self, sesiones):
            pass

        def de_usuarios(self, ids):
            raise RuntimeError("sin base")

    monkeypatch.setattr(servicio, "get_emisor", lambda: EmisorFalso())
    monkeypatch.setattr(push.repositorio, "SuscripcionesPostgres", Rota)
    with caplog.at_level(logging.WARNING, logger="inventaio.push"):
        assert servicio.notificar_recordatorio([4], "T", "M", None) is None
    assert "push recordatorio: falló (RuntimeError)" in caplog.text


def test_sin_vapid_el_recordatorio_no_intenta_push(monkeypatch):
    import push.repositorio

    monkeypatch.setattr(servicio, "get_emisor", lambda: None)
    monkeypatch.setattr(push.repositorio, "SuscripcionesPostgres", None)      # fallaría si se usara
    assert servicio.notificar_recordatorio([4], "T", "M", None) is None


# ── Resumen diario ───────────────────────────────────

class ConsultaFalsa:
    def __init__(self, usuarios):
        self.usuarios = usuarios

    def query(self, modelo):
        return self

    def filter(self, *condiciones):
        return self

    def all(self):
        return self.usuarios


SABADO = datetime(2026, 12, 12, 13, 15, tzinfo=resumen.BOGOTA)
DOMINGO = datetime(2026, 12, 13, 13, 15, tzinfo=resumen.BOGOTA)


@pytest.fixture
def escenario(monkeypatch):
    monkeypatch.setattr(resumen, "cargar_ubicaciones", lambda db: {2: {"nombre": "LA 21", "tipo": "sucursal"}})
    usuarios = [_usuario(1, "gerente"), _usuario(2, "admin_bodega"), _usuario(3, "admin_sucursal", 2),
                _usuario(4, "admin_sucursal", 2)]
    repo = SuscripcionesMemoria()
    for u in usuarios:
        repo.guardar(u.id, f"https://fcm.googleapis.com/{u.id}", "p", "a")
    criticas = {1: 1234, 2: 1, 3: 7, 4: 0}
    return ConsultaFalsa(usuarios), repo, (lambda db, u: criticas[u.id])


def test_resumen_con_el_alcance_de_cada_rol(escenario):
    db, repo, contar = escenario
    emisor = EmisorFalso()
    totales = resumen.resumir(db, repo, emisor, contar=contar, ahora=SABADO)
    assert {u: d["cuerpo"] for u, _, d in emisor.enviados} == {
        1: "Tienes 1.234 alertas críticas en todas las ubicaciones",
        2: "Tienes 1 alerta crítica en la Bodega Central",
        3: "Tienes 7 alertas críticas en LA 21"}                               # el 4 no tiene críticas: nada
    assert all(d["enlace"] == "/alertas" for _, _, d in emisor.enviados)
    assert totales == {"usuarios": 4, "con_criticas": 3, "enviadas": 3, "vencidas": 0, "fallidas": 0}


def test_el_domingo_no_se_envia_salvo_forzado(escenario):
    db, repo, contar = escenario
    emisor = EmisorFalso()
    assert resumen.resumir(db, repo, emisor, contar=contar, ahora=DOMINGO) == {"omitido": "domingo"}
    assert emisor.enviados == []
    assert resumen.resumir(db, repo, emisor, contar=contar, ahora=DOMINGO, forzar=True)["enviadas"] == 3


def test_resumen_sin_suscritos_no_consulta_nada():
    class SinBase:
        def __getattr__(self, nombre):
            raise AssertionError(f"la base no debía usarse: {nombre}")

    totales = resumen.resumir(SinBase(), SuscripcionesMemoria(), EmisorFalso(), contar=None, ahora=SABADO)
    assert totales == {"usuarios": 0, "con_criticas": 0, "enviadas": 0, "vencidas": 0, "fallidas": 0}


def test_ubicacion_sin_nombre():
    assert resumen.ubicacion_de(_usuario(5, "admin_sucursal", 99), {}) == "tu sucursal"


def test_el_comando_sin_vapid_sale_con_2(monkeypatch, capsys):
    monkeypatch.setattr(resumen, "get_emisor", lambda: None)
    assert resumen.main([]) == 2
    assert "No hay clave VAPID" in capsys.readouterr().err
