"""
InventAI/o — Recordatorios del gerente (INV-39, H4b): POST /api/admin/recordatorios, solo gerente.

Una notificación por destinatario activo: una persona, los usuarios de una ubicación (sus administradores) o todos
los usuarios activos menos quien envía. Llegan a la campana de notificaciones de cada uno (notificaciones/router.py).
INV-71: además, por push a los dispositivos suscritos de cada destinatario, en segundo plano (el gerente no espera).
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from auth.dependencies import require_role
from core.database import get_db
from core.ubicaciones import cargar_ubicaciones
from models.notificacion import Notificacion
from models.usuario import Usuario
from push.servicio import notificar_recordatorio
from schemas.notificaciones import RecordatorioCrear, RecordatorioEnviado

router = APIRouter(prefix="/api/admin", tags=["Administración"])


def destinatarios(db: Session, body: RecordatorioCrear, remitente: Usuario) -> list[Usuario]:
    activos = db.query(Usuario).filter(Usuario.activo.is_(True))
    if body.para == "usuario":
        usuario = activos.filter(Usuario.id == body.id_usuario).first()
        if usuario is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="El usuario no existe o está desactivado")
        return [usuario]
    if body.para == "sucursal":
        if body.id_sucursal not in cargar_ubicaciones(db):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="La ubicación no existe")
        usuarios = activos.filter(Usuario.id_sucursal == body.id_sucursal).all()
        if not usuarios:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="La ubicación no tiene usuarios activos")
        return usuarios
    return activos.filter(Usuario.id != remitente.id).all()


@router.post("/recordatorios", response_model=RecordatorioEnviado, status_code=status.HTTP_201_CREATED,
             summary="Enviar un recordatorio (solo gerente)",
             description=("Crea una notificación para cada destinatario activo: una persona, los usuarios de una "
                          "ubicación o todos menos quien envía. `enlace` lleva a una página de la aplicación."))
def enviar_recordatorio(body: RecordatorioCrear, segundo_plano: BackgroundTasks,
                        gerente: Usuario = Depends(require_role(["gerente"])), db: Session = Depends(get_db)):
    para = destinatarios(db, body, gerente)
    db.add_all([Notificacion(id_destinatario=u.id, id_remitente=gerente.id, titulo=body.titulo, mensaje=body.mensaje,
                             enlace=body.enlace) for u in para])
    db.commit()
    segundo_plano.add_task(notificar_recordatorio, [u.id for u in para], body.titulo, body.mensaje, body.enlace)
    return RecordatorioEnviado(enviados=len(para))
