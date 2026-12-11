"""
InventAI/o — Auditoría del panel de usuarios del gerente (INV-39, H4a): app.auditoria_usuarios (database/init.sql).
"""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB

from core.database import Base


class AuditoriaUsuario(Base):
    __tablename__ = "auditoria_usuarios"
    __table_args__ = ({"schema": "app"},)

    id = Column(Integer, primary_key=True)
    ocurrido_en = Column(DateTime, nullable=False, server_default=func.now())
    id_actor = Column(Integer, ForeignKey("app.usuarios.id"), nullable=False)
    id_usuario = Column(Integer, ForeignKey("app.usuarios.id"), nullable=False)
    accion = Column(String(30), nullable=False)
    detalle = Column(JSONB, nullable=False, default=dict)
