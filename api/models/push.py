"""
InventAI/o — Suscripciones push (INV-71): app.suscripciones_push (database/init.sql), una por dispositivo.
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, func

from core.database import Base
from models.usuario import Usuario  # noqa: F401 -- registra app.usuarios, a la que apunta la clave foránea


class SuscripcionPush(Base):
    __tablename__ = "suscripciones_push"
    __table_args__ = ({"schema": "app"},)

    id = Column(Integer, primary_key=True)
    id_usuario = Column(Integer, ForeignKey("app.usuarios.id"), nullable=False)
    endpoint = Column(String(1000), nullable=False, unique=True)
    p256dh = Column(String(200), nullable=False)
    auth = Column(String(100), nullable=False)
    creada_en = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    ultimo_envio = Column(DateTime(timezone=True), nullable=True)
