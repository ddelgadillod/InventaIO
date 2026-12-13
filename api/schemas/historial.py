"""
InventAI/o — Esquemas del historial de conversaciones con Vera (INV-37, docs/INV-37-requerimientos.md).
"""
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Responsable(BaseModel):
    nombre: str | None = Field(None, description="Vacío si el ambiente no lo tiene configurado: el aviso dice «pendiente»")
    correo: str | None = Field(None, description="El canal para consultar, corregir o suprimir los datos")


class Aviso(BaseModel):
    version: str = Field(description="La versión vigente del aviso de privacidad; cada decisión guarda la suya")
    retencion_dias: int
    responsable: Responsable


class Decision(BaseModel):
    aceptado: bool
    version_aviso: str
    registrado_en: datetime


class EstadoConsentimiento(BaseModel):
    decision: Decision | None = Field(None, description="La decisión vigente; vacía si el usuario nunca decidió")
    aviso: Aviso


class CambioConsentimiento(BaseModel):
    aceptado: bool = Field(description="true: guardar mis conversaciones; false: no guardar (borra lo guardado)")

    model_config = ConfigDict(extra="forbid")


class ResultadoConsentimiento(EstadoConsentimiento):
    conversaciones_borradas: int = Field(0, description="Las que se borraron al pasar a «No guardar»")


class ResumenConversacion(BaseModel):
    id: UUID
    titulo: str
    creada_en: datetime
    actualizada_en: datetime
    mensajes: int = Field(description="Mensajes vigentes (de los últimos 90 días)")


class ListaConversaciones(BaseModel):
    items: list[ResumenConversacion]


class MensajeGuardado(BaseModel):
    rol: str
    texto: str
    bloques: list[dict] = Field(default_factory=list, description="Las tablas, tarjetas y gráficas de la respuesta")
    respaldo: bool = False
    creado_en: datetime


class ConversacionCompleta(BaseModel):
    id: UUID
    titulo: str
    creada_en: datetime
    actualizada_en: datetime
    mensajes: list[MensajeGuardado]


class Borradas(BaseModel):
    borradas: int
