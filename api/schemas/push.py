"""
InventAI/o — Esquemas de las notificaciones push (INV-71). La suscripción tiene la forma de `PushSubscription.toJSON()`
del navegador; solo se aceptan direcciones de los servicios de push conocidos.
"""
from pydantic import BaseModel, ConfigDict, Field, field_validator

from push.envio import servicio_permitido


def _direccion(endpoint: str) -> str:
    if not servicio_permitido(endpoint):
        raise ValueError("La dirección no es de un servicio de push conocido (Google, Mozilla, Apple o Microsoft)")
    return endpoint


class ClavesNavegador(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class SuscripcionNueva(BaseModel):
    endpoint: str = Field(max_length=1000, description="La dirección que da el servicio de push del navegador")
    keys: ClavesNavegador
    expirationTime: int | None = Field(None, description="La manda el navegador; no se usa")

    model_config = ConfigDict(extra="forbid")
    _validar = field_validator("endpoint")(_direccion)


class SuscripcionBaja(BaseModel):
    endpoint: str = Field(max_length=1000)

    model_config = ConfigDict(extra="forbid")


class ClavePublica(BaseModel):
    clave_publica: str = Field(description="La clave pública VAPID (applicationServerKey), en base64url")


class Dispositivos(BaseModel):
    dispositivos: int = Field(description="Cuántos dispositivos del usuario reciben notificaciones")
