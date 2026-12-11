"""
InventAI/o — Notificaciones dentro de la aplicación (INV-39, H4b): app.notificaciones (database/init.sql).
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, func

from core.database import Base


class Notificacion(Base):
    __tablename__ = "notificaciones"
    __table_args__ = ({"schema": "app"},)

    id = Column(Integer, primary_key=True)
    id_destinatario = Column(Integer, ForeignKey("app.usuarios.id"), nullable=False)
    id_remitente = Column(Integer, ForeignKey("app.usuarios.id"), nullable=False)
    titulo = Column(String(120), nullable=False)
    mensaje = Column(String(1000), nullable=False)
    enlace = Column(String(100), nullable=True)
    creada_en = Column(DateTime, nullable=False, server_default=func.now())
    leida_en = Column(DateTime, nullable=True)
