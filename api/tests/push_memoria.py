"""INV-71 — Las suscripciones push en memoria, con la interfaz de push.repositorio.SuscripcionesPostgres, para las
pruebas sin Postgres. La de Postgres se prueba contra la base en test_push_integracion.py."""
import base64
import os

import http_ece
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


class SuscripcionesMemoria:
    def __init__(self, inactivos: set[int] | None = None):
        self.filas: list[dict] = []
        self.inactivos = inactivos or set()
        self.marcadas: list[int] = []
        self._siguiente = 1

    def guardar(self, id_usuario, endpoint, p256dh, auth):
        for f in self.filas:
            if f["endpoint"] == endpoint:
                f.update(id_usuario=id_usuario, p256dh=p256dh, auth=auth)
                return
        self.filas.append({"id": self._siguiente, "id_usuario": id_usuario, "endpoint": endpoint, "p256dh": p256dh,
                           "auth": auth})
        self._siguiente += 1

    def borrar(self, id_usuario, endpoint):
        antes = len(self.filas)
        self.filas = [f for f in self.filas if not (f["endpoint"] == endpoint and f["id_usuario"] == id_usuario)]
        return len(self.filas) < antes

    def contar(self, id_usuario):
        return sum(f["id_usuario"] == id_usuario for f in self.filas)

    def de_usuarios(self, ids):
        return [dict(f) for f in self.filas if f["id_usuario"] in ids and f["id_usuario"] not in self.inactivos]

    def usuarios_suscritos(self):
        return sorted({f["id_usuario"] for f in self.filas} - self.inactivos)

    def quitar(self, ids_suscripcion):
        self.filas = [f for f in self.filas if f["id"] not in ids_suscripcion]

    def marcar_envio(self, ids_suscripcion):
        self.marcadas += list(ids_suscripcion)


def b64url(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


class Navegador:
    """Un navegador de mentira: tiene sus claves de suscripción y descifra lo que le llega, como haría el real."""

    def __init__(self, endpoint="https://fcm.googleapis.com/fcm/send/abc123"):
        self.endpoint = endpoint
        self.privada = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        publica = self.privada.public_key().public_bytes(serialization.Encoding.X962,
                                                         serialization.PublicFormat.UncompressedPoint)
        self.suscripcion = {"endpoint": endpoint, "keys": {"p256dh": b64url(publica), "auth": b64url(self.auth)}}

    def descifrar(self, cuerpo: bytes) -> bytes:
        return http_ece.decrypt(cuerpo, private_key=self.privada, auth_secret=self.auth, version="aes128gcm")
