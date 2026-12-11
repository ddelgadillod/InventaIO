"""
InventAI/o — Esquemas de los recordatorios y las notificaciones (INV-39, H4b).
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# Las páginas a las que puede llevar un recordatorio: rutas internas de la web, nunca una dirección externa
ENLACES = ("/dashboard", "/inventario", "/alertas", "/reportes", "/predicciones", "/recomendaciones")
Enlace = Literal["/dashboard", "/inventario", "/alertas", "/reportes", "/predicciones", "/recomendaciones"]


def _texto_limpio(valor: str) -> str:
    valor = valor.strip()
    if not valor:
        raise ValueError("No puede quedar vacío")
    return valor


class RecordatorioCrear(BaseModel):
    """`para`: una persona (id_usuario), una ubicación (id_sucursal: sus administradores) o todos los usuarios activos,
    menos quien envía."""
    para: Literal["usuario", "sucursal", "todos"]
    id_usuario: int | None = None
    id_sucursal: int | None = None
    titulo: str = Field(..., min_length=1, max_length=120)
    mensaje: str = Field(..., min_length=1, max_length=1000)
    enlace: Enlace | None = None

    @field_validator("titulo", "mensaje")
    @classmethod
    def sin_vacios(cls, valor: str) -> str:
        return _texto_limpio(valor)

    @model_validator(mode="after")
    def destino_completo(self):
        if self.para == "usuario" and (self.id_usuario is None or self.id_sucursal is not None):
            raise ValueError("Para una persona va solo id_usuario")
        if self.para == "sucursal" and (self.id_sucursal is None or self.id_usuario is not None):
            raise ValueError("Para una ubicación va solo id_sucursal")
        if self.para == "todos" and (self.id_usuario is not None or self.id_sucursal is not None):
            raise ValueError("Para todos no va ni id_usuario ni id_sucursal")
        return self

    model_config = {"extra": "forbid", "json_schema_extra": {"example": {
        "para": "sucursal", "id_sucursal": 2, "titulo": "Revisar stock crítico",
        "mensaje": "Por favor revisen las alertas críticas de hoy antes del cierre.", "enlace": "/alertas"}}}


class RecordatorioEnviado(BaseModel):
    enviados: int


class NotificacionVista(BaseModel):
    id: int
    titulo: str
    mensaje: str
    enlace: str | None = None
    remitente: str
    creada_en: datetime
    leida: bool


class NotificacionList(BaseModel):
    items: list[NotificacionVista]
    no_leidas: int


class Marcadas(BaseModel):
    marcadas: int
