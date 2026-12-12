"""
InventAI/o — Pydantic schemas for Auth module
Request/response models for login, tokens, profile, password change.
"""
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

# ── Requests ────────────────────────────────────────

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)

    model_config = {"json_schema_extra": {"example": {
        "email": "gerente@inventaio.co",
        "password": "admin123"
    }}}


class RefreshRequest(BaseModel):
    refresh_token: str


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)

    model_config = {"json_schema_extra": {"example": {
        "current_password": "admin123",
        "new_password": "nuevaPassword456"
    }}}


class PerfilUpdateRequest(BaseModel):
    """INV-39 (H2): la persona solo cambia su nombre. El correo, el rol y la sucursal los cambia el gerente; un campo de
    más se rechaza (extra=forbid), para que nadie se cambie el rol por aquí."""
    nombre: str = Field(..., min_length=1, max_length=100)

    @field_validator("nombre")
    @classmethod
    def sin_espacios_sobrantes(cls, valor: str) -> str:
        valor = " ".join(valor.split())
        if not valor:
            raise ValueError("El nombre no puede quedar vacío")
        return valor

    model_config = {"extra": "forbid", "json_schema_extra": {"example": {"nombre": "Laura Gómez"}}}


# ── Responses ───────────────────────────────────────

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserProfile(BaseModel):
    id: int
    email: str
    nombre: str
    rol: str
    id_sucursal: int | None = None
    sucursal_nombre: str | None = None
    activo: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class MessageResponse(BaseModel):
    message: str
