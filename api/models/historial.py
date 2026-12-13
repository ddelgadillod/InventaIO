"""
InventAI/o — Historial de conversaciones con Vera (INV-37): app.consentimientos, app.conversaciones y app.mensajes_chat
(database/init.sql). Las fechas van con zona horaria.
"""
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

from core.database import Base
from models.usuario import Usuario  # noqa: F401 -- registra app.usuarios, a la que apuntan las claves foráneas


class Consentimiento(Base):
    __tablename__ = "consentimientos"
    __table_args__ = ({"schema": "app"},)

    id = Column(Integer, primary_key=True)
    id_usuario = Column(Integer, ForeignKey("app.usuarios.id"), nullable=False)
    tipo = Column(String(30), nullable=False)
    aceptado = Column(Boolean, nullable=False)
    version_aviso = Column(String(20), nullable=False)
    registrado_en = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Conversacion(Base):
    __tablename__ = "conversaciones"
    __table_args__ = ({"schema": "app"},)

    id = Column(Uuid, primary_key=True)
    id_usuario = Column(Integer, ForeignKey("app.usuarios.id"), nullable=False)
    titulo = Column(String(80), nullable=False)
    creada_en = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    actualizada_en = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class MensajeChatGuardado(Base):
    __tablename__ = "mensajes_chat"
    __table_args__ = ({"schema": "app"},)

    id = Column(BigInteger, primary_key=True)
    id_conversacion = Column(Uuid, ForeignKey("app.conversaciones.id", ondelete="CASCADE"), nullable=False)
    rol = Column(String(10), nullable=False)
    texto = Column(Text, nullable=False)
    bloques = Column(JSONB, nullable=True)
    respaldo = Column(Boolean, nullable=False, default=False)
    creado_en = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
