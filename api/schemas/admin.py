"""
InventAI/o — Esquemas del panel de usuarios del gerente (INV-39, H4a).
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

Rol = Literal["gerente", "admin_sucursal", "admin_bodega"]
Accion = Literal["crear", "editar", "desactivar", "activar", "restablecer_clave"]


def _nombre_limpio(valor: str | None) -> str | None:
    if valor is None:
        return None
    valor = " ".join(valor.split())
    if not valor:
        raise ValueError("El nombre no puede quedar vacío")
    return valor


class UsuarioAdmin(BaseModel):
    id: int
    email: str
    nombre: str
    rol: Rol
    id_sucursal: int | None = None
    sucursal_nombre: str | None = None
    activo: bool
    created_at: datetime
    updated_at: datetime


class UsuarioAdminList(BaseModel):
    items: list[UsuarioAdmin]


class UsuarioCrear(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    rol: Rol
    id_sucursal: int | None = None

    @field_validator("nombre")
    @classmethod
    def limpiar_nombre(cls, valor: str | None) -> str | None:
        return _nombre_limpio(valor)

    model_config = {"extra": "forbid", "json_schema_extra": {"example": {
        "nombre": "Ana Pérez", "email": "ana.perez@inventaio.co", "rol": "admin_sucursal", "id_sucursal": 2}}}


class UsuarioEditar(BaseModel):
    """Solo los campos que cambian. La clave no va aquí: se restablece aparte."""
    nombre: str | None = Field(None, min_length=1, max_length=100)
    email: EmailStr | None = None
    rol: Rol | None = None
    id_sucursal: int | None = None

    @field_validator("nombre")
    @classmethod
    def limpiar_nombre(cls, valor: str | None) -> str | None:
        return _nombre_limpio(valor)

    model_config = {"extra": "forbid", "json_schema_extra": {"example": {"rol": "admin_sucursal", "id_sucursal": 3}}}


class UsuarioConClave(BaseModel):
    """Al crear o restablecer: la clave aleatoria se muestra esta sola vez; no se guarda en claro."""
    usuario: UsuarioAdmin
    clave: str


class EventoAuditoria(BaseModel):
    id: int
    ocurrido_en: datetime
    actor: str
    usuario: str
    accion: Accion
    detalle: dict


class AuditoriaList(BaseModel):
    items: list[EventoAuditoria]
