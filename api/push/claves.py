"""
InventAI/o — Claves VAPID de las notificaciones push (INV-71, RFC 8292).

La clave privada es una P-256 en PKCS8 DER, en base64url y en una sola línea: así cabe en el Secret de k8s y en el .env.
La genera `desplegar.sh` la primera vez (con openssl) y la guarda en Parameter Store; en local:

    python -m push.claves        # imprime VAPID_CLAVE_PRIVADA=… para el .env

La clave pública (la que el navegador usa para suscribirse) se deriva de la privada.
"""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64url(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def de_b64url(texto: str) -> bytes:
    texto = texto.strip()
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def nueva_clave() -> str:
    clave = ec.generate_private_key(ec.SECP256R1())
    return b64url(clave.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))


def cargar_clave(texto: str) -> ec.EllipticCurvePrivateKey:
    clave = serialization.load_der_private_key(de_b64url(texto), password=None)
    if not isinstance(clave, ec.EllipticCurvePrivateKey) or clave.curve.name != "secp256r1":
        raise ValueError("la clave VAPID debe ser una clave privada P-256")
    return clave


def clave_publica(clave: ec.EllipticCurvePrivateKey) -> str:
    """La clave pública sin comprimir (65 bytes) en base64url: el `applicationServerKey` del navegador."""
    return b64url(clave.public_key().public_bytes(serialization.Encoding.X962,
                                                  serialization.PublicFormat.UncompressedPoint))


if __name__ == "__main__":
    print(f"VAPID_CLAVE_PRIVADA={nueva_clave()}")
