"""
InventAI/o — Suscripciones push en app.suscripciones_push (INV-71).

Cada método abre y cierra su sesión: el envío corre en segundo plano, después de responder, y el resumen diario corre
como comando. Las pruebas usan un doble en memoria con la misma interfaz (tests/push_memoria.py).
"""
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from models.push import SuscripcionPush
from models.usuario import Usuario


class SuscripcionesPostgres:
    def __init__(self, sesiones):
        self.sesiones = sesiones

    def guardar(self, id_usuario: int, endpoint: str, p256dh: str, auth: str) -> None:
        """La suscripción de este dispositivo. La misma dirección se actualiza y pasa a quien la guarda (otra persona
        en el mismo navegador)."""
        with self.sesiones() as db:
            db.execute(insert(SuscripcionPush).values(id_usuario=id_usuario, endpoint=endpoint, p256dh=p256dh,
                                                      auth=auth)
                       .on_conflict_do_update(index_elements=[SuscripcionPush.endpoint],
                                              set_={"id_usuario": id_usuario, "p256dh": p256dh, "auth": auth}))
            db.commit()

    def borrar(self, id_usuario: int, endpoint: str) -> bool:
        with self.sesiones() as db:
            hecho = db.execute(delete(SuscripcionPush).where(SuscripcionPush.endpoint == endpoint,
                                                             SuscripcionPush.id_usuario == id_usuario)).rowcount
            db.commit()
            return hecho > 0

    def contar(self, id_usuario: int) -> int:
        with self.sesiones() as db:
            return db.execute(select(func.count()).select_from(SuscripcionPush)
                              .where(SuscripcionPush.id_usuario == id_usuario)).scalar()

    def de_usuarios(self, ids: list[int]) -> list[dict]:
        """Las suscripciones de esos usuarios, si están activos."""
        if not ids:
            return []
        with self.sesiones() as db:
            filas = db.execute(select(SuscripcionPush).join(Usuario, Usuario.id == SuscripcionPush.id_usuario)
                               .where(SuscripcionPush.id_usuario.in_(ids), Usuario.activo.is_(True))).scalars().all()
            return [{"id": s.id, "id_usuario": s.id_usuario, "endpoint": s.endpoint, "p256dh": s.p256dh,
                     "auth": s.auth} for s in filas]

    def usuarios_suscritos(self) -> list[int]:
        with self.sesiones() as db:
            return list(db.execute(select(SuscripcionPush.id_usuario).join(Usuario, Usuario.id == SuscripcionPush.id_usuario)
                                   .where(Usuario.activo.is_(True)).distinct()).scalars().all())

    def quitar(self, ids_suscripcion: list[int]) -> None:
        """Borra las vencidas (el servicio de push respondió 404 o 410)."""
        if not ids_suscripcion:
            return
        with self.sesiones() as db:
            db.execute(delete(SuscripcionPush).where(SuscripcionPush.id.in_(ids_suscripcion)))
            db.commit()

    def marcar_envio(self, ids_suscripcion: list[int]) -> None:
        if not ids_suscripcion:
            return
        with self.sesiones() as db:
            db.execute(update(SuscripcionPush).where(SuscripcionPush.id.in_(ids_suscripcion))
                       .values(ultimo_envio=datetime.now(UTC)))
            db.commit()
