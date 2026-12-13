"""
InventAI/o — Envío de notificaciones Web Push (INV-71, docs/INV-71-requerimientos.md).

Un envío es un POST a la dirección de la suscripción (RFC 8030), con el contenido cifrado para ese navegador (RFC 8291,
aes128gcm, con http-ece) y firmado con la clave VAPID (RFC 8292, un JWT ES256 con PyJWT). Es lo que hace pywebpush, sin
sus dependencias (aiohttp y requests): el Core API ya tiene httpx.

Solo se envía a los servicios de push conocidos: la dirección la manda el navegador, y el Core API, con su salida a
internet abierta al 443, no debe hacer peticiones a cualquier sitio. El contenido viaja cifrado de punta a punta: el
servicio de push no lo puede leer.
"""
import json
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import http_ece
import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from push.claves import cargar_clave, clave_publica, de_b64url

# Google (Chrome y Android), Mozilla (Firefox), Apple (Safari e iPhone) y Microsoft (Edge)
SERVICIOS_PUSH = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "push.services.mozilla.com",
                  "web.push.apple.com", "notify.windows.com")
VIGENCIA_FIRMA_S = 12 * 3600          # el JWT de VAPID no puede durar más de 24 h


def servicio_permitido(endpoint: str) -> bool:
    try:
        partes = urlsplit(endpoint)
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    return partes.scheme == "https" and any(host == s or host.endswith("." + s) for s in SERVICIOS_PUSH)


@dataclass(frozen=True)
class Envio:
    """`codigo`: la respuesta del servicio (None si no hubo); `vencida`: la suscripción ya no sirve y se borra."""
    codigo: int | None
    vencida: bool

    @property
    def entregado(self) -> bool:
        return self.codigo is not None and 200 <= self.codigo < 300


class EmisorPush:
    def __init__(self, clave_privada: str, contacto: str, ttl_s: int = 43200, timeout_s: float = 10.0,
                 transporte: httpx.BaseTransport | None = None):
        self.clave = cargar_clave(clave_privada)
        self.publica = clave_publica(self.clave)
        self.contacto, self.ttl_s = contacto, ttl_s
        self._http = httpx.Client(timeout=timeout_s, transport=transporte)

    def firma(self, endpoint: str) -> str:
        partes = urlsplit(endpoint)
        token = jwt.encode({"aud": f"{partes.scheme}://{partes.netloc}", "exp": int(time.time()) + VIGENCIA_FIRMA_S,
                            "sub": self.contacto}, self.clave, algorithm="ES256")
        return f"vapid t={token},k={self.publica}"

    @staticmethod
    def cifrar(p256dh: str, auth: str, cuerpo: bytes) -> bytes:
        return http_ece.encrypt(cuerpo, salt=os.urandom(16), private_key=ec.generate_private_key(ec.SECP256R1()),
                                dh=de_b64url(p256dh), auth_secret=de_b64url(auth), version="aes128gcm")

    def enviar(self, suscripcion: dict, datos: dict) -> Envio:
        endpoint = suscripcion["endpoint"]
        if not servicio_permitido(endpoint):
            return Envio(None, True)
        try:
            cuerpo = self.cifrar(suscripcion["p256dh"], suscripcion["auth"],
                                 json.dumps(datos, ensure_ascii=False).encode())
        except (ValueError, TypeError):
            return Envio(None, True)                    # claves del navegador inválidas: no hay cómo enviarle
        try:
            r = self._http.post(endpoint, content=cuerpo, headers={
                "Authorization": self.firma(endpoint), "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream", "TTL": str(self.ttl_s), "Urgency": "normal"})
        except httpx.HTTPError:
            return Envio(None, False)
        return Envio(r.status_code, r.status_code in (404, 410))
