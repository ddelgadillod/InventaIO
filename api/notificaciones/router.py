"""
InventAI/o — Las notificaciones de cada persona (INV-39, H4b): /api/notificaciones, cualquier rol, solo las propias.

La web las consulta cada minuto con la pestaña a la vista (CampanaNotificaciones). Sin caché de lecturas: son de
cada persona y cambian al marcarlas. Una notificación de otra persona responde 404, como si no existiera.
"""
from datetime import UTC

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from core.database import get_db
from models.notificacion import Notificacion
from models.usuario import Usuario
from schemas.notificaciones import Marcadas, NotificacionList, NotificacionVista

router = APIRouter(prefix="/api/notificaciones", tags=["Notificaciones"])


@router.get("", response_model=NotificacionList, summary="Mis notificaciones",
            description="Las más recientes de quien consulta, y cuántas no ha leído.")
def mis_notificaciones(limite: int = Query(30, ge=1, le=100), user: Usuario = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    filas = (db.query(Notificacion, Usuario.nombre)
             .join(Usuario, Usuario.id == Notificacion.id_remitente)
             .filter(Notificacion.id_destinatario == user.id)
             .order_by(Notificacion.creada_en.desc(), Notificacion.id.desc())
             .limit(limite).all())
    no_leidas = (db.query(func.count(Notificacion.id))
                 .filter(Notificacion.id_destinatario == user.id, Notificacion.leida_en.is_(None)).scalar())
    return NotificacionList(no_leidas=no_leidas, items=[
        # La base guarda NOW() sin zona, en UTC: con la zona, la web la muestra en la hora de Bogotá
        NotificacionVista(id=n.id, titulo=n.titulo, mensaje=n.mensaje, enlace=n.enlace, remitente=remitente,
                          creada_en=n.creada_en.replace(tzinfo=UTC), leida=n.leida_en is not None)
        for n, remitente in filas
    ])


@router.post("/{id_notificacion}/leida", response_model=Marcadas, summary="Marcar una notificación como leída")
def marcar_leida(id_notificacion: int, user: Usuario = Depends(get_current_user), db: Session = Depends(get_db)):
    notificacion = (db.query(Notificacion)
                    .filter(Notificacion.id == id_notificacion, Notificacion.id_destinatario == user.id).first())
    if notificacion is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notificación no encontrada")
    if notificacion.leida_en is None:
        notificacion.leida_en = func.now()
        db.commit()
        return Marcadas(marcadas=1)
    return Marcadas(marcadas=0)


@router.post("/leidas", response_model=Marcadas, summary="Marcar todas mis notificaciones como leídas")
def marcar_todas(user: Usuario = Depends(get_current_user), db: Session = Depends(get_db)):
    marcadas = (db.query(Notificacion)
                .filter(Notificacion.id_destinatario == user.id, Notificacion.leida_en.is_(None))
                .update({Notificacion.leida_en: func.now()}, synchronize_session=False))
    db.commit()
    return Marcadas(marcadas=marcadas)
