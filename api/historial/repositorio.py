"""
InventAI/o — Historial de conversaciones con Vera (INV-37, docs/INV-37-requerimientos.md).

`HistorialPostgres` guarda y lee el historial en app.consentimientos, app.conversaciones y app.mensajes_chat. Cada
método abre y cierra su propia sesión: el chat lo usa antes y después de un flujo de hasta 120 s, sin retener una
conexión mientras transmite (X12 de INV-36). Las pruebas usan un doble en memoria con la misma interfaz
(tests/historial_memoria.py).

Reglas que cumple cualquier implementación:
- solo se ve, se continúa y se borra lo propio: lo ajeno se trata como inexistente;
- los mensajes de más de `retencion_dias` no se muestran aunque el borrado por plazo no haya corrido todavía;
- pasar a «No guardar» borra todas las conversaciones del usuario (la revocación del artículo 9 de la Ley 1581).
"""
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, func, select

from models.historial import Consentimiento, Conversacion, MensajeChatGuardado

TIPO = "historial_chat"
LARGO_TITULO = 80


def titulo_de(pregunta: str) -> str:
    """La primera pregunta, en una sola línea y recortada a 80 caracteres."""
    texto = " ".join(pregunta.split())
    return texto if len(texto) <= LARGO_TITULO else texto[:LARGO_TITULO - 1].rstrip() + "…"


class HistorialPostgres:
    def __init__(self, sesiones, retencion_dias: int = 90):
        self.sesiones, self.retencion_dias = sesiones, retencion_dias

    def _limite(self) -> datetime:
        return datetime.now(UTC) - timedelta(days=self.retencion_dias)

    # ── Consentimiento ──

    def consentimiento(self, id_usuario: int) -> dict | None:
        with self.sesiones() as db:
            fila = db.execute(
                select(Consentimiento).where(Consentimiento.id_usuario == id_usuario, Consentimiento.tipo == TIPO)
                .order_by(Consentimiento.registrado_en.desc(), Consentimiento.id.desc()).limit(1)).scalar_one_or_none()
            return None if fila is None else {"aceptado": fila.aceptado, "version_aviso": fila.version_aviso,
                                               "registrado_en": fila.registrado_en}

    def acepto(self, id_usuario: int) -> bool:
        vigente = self.consentimiento(id_usuario)
        return bool(vigente and vigente["aceptado"])

    def registrar_consentimiento(self, id_usuario: int, aceptado: bool, version_aviso: str) -> tuple[dict, int]:
        """Agrega la decisión. Con «No guardar», borra en la misma transacción las conversaciones del usuario.
        Devuelve la decisión vigente y cuántas conversaciones se borraron."""
        with self.sesiones() as db:
            borradas = 0 if aceptado else self._borrar_todas(db, id_usuario)
            fila = Consentimiento(id_usuario=id_usuario, tipo=TIPO, aceptado=aceptado, version_aviso=version_aviso)
            db.add(fila)
            db.commit()
            db.refresh(fila)
            return {"aceptado": fila.aceptado, "version_aviso": fila.version_aviso,
                    "registrado_en": fila.registrado_en}, borradas

    # ── Conversaciones ──

    def es_suya(self, id_usuario: int, id_conversacion: uuid.UUID) -> bool:
        with self.sesiones() as db:
            return db.execute(select(exists().where(Conversacion.id == id_conversacion,
                                                    Conversacion.id_usuario == id_usuario))).scalar()

    def guardar_turno(self, id_usuario: int, id_conversacion: uuid.UUID, pregunta: str, respuesta: str,
                      bloques: list, respaldo: bool) -> None:
        """La pregunta y la respuesta de un turno terminado. Crea la conversación si todavía no existe."""
        with self.sesiones() as db:
            conversacion = db.get(Conversacion, id_conversacion)
            ahora = datetime.now(UTC)
            if conversacion is None:
                conversacion = Conversacion(id=id_conversacion, id_usuario=id_usuario, titulo=titulo_de(pregunta),
                                            creada_en=ahora, actualizada_en=ahora)
                db.add(conversacion)
                db.flush()
            elif conversacion.id_usuario != id_usuario:
                raise PermissionError("la conversación es de otro usuario")
            conversacion.actualizada_en = ahora
            db.add_all([
                MensajeChatGuardado(id_conversacion=id_conversacion, rol="usuario", texto=pregunta, creado_en=ahora),
                MensajeChatGuardado(id_conversacion=id_conversacion, rol="agente", texto=respuesta,
                                    bloques=bloques or None, respaldo=respaldo, creado_en=ahora),
            ])
            db.commit()

    def listar(self, id_usuario: int) -> list[dict]:
        """Las conversaciones del usuario con algún mensaje vigente, de la más reciente a la más antigua."""
        with self.sesiones() as db:
            vigentes = (select(MensajeChatGuardado.id_conversacion, func.count().label("mensajes"))
                        .where(MensajeChatGuardado.creado_en >= self._limite())
                        .group_by(MensajeChatGuardado.id_conversacion).subquery())
            filas = db.execute(
                select(Conversacion, vigentes.c.mensajes).join(vigentes, vigentes.c.id_conversacion == Conversacion.id)
                .where(Conversacion.id_usuario == id_usuario)
                .order_by(Conversacion.actualizada_en.desc())).all()
            return [{"id": c.id, "titulo": c.titulo, "creada_en": c.creada_en, "actualizada_en": c.actualizada_en,
                     "mensajes": n} for c, n in filas]

    def mensajes(self, id_usuario: int, id_conversacion: uuid.UUID) -> dict | None:
        """La conversación con sus mensajes vigentes, o None si no es suya, no existe o ya no tiene mensajes."""
        with self.sesiones() as db:
            conversacion = db.get(Conversacion, id_conversacion)
            if conversacion is None or conversacion.id_usuario != id_usuario:
                return None
            filas = db.execute(
                select(MensajeChatGuardado).where(MensajeChatGuardado.id_conversacion == id_conversacion,
                                                  MensajeChatGuardado.creado_en >= self._limite())
                .order_by(MensajeChatGuardado.id)).scalars().all()
            if not filas:
                return None
            return {"id": conversacion.id, "titulo": conversacion.titulo, "creada_en": conversacion.creada_en,
                    "actualizada_en": conversacion.actualizada_en,
                    "mensajes": [{"rol": m.rol, "texto": m.texto, "bloques": m.bloques or [], "respaldo": m.respaldo,
                                  "creado_en": m.creado_en} for m in filas]}

    def borrar(self, id_usuario: int, id_conversacion: uuid.UUID) -> bool:
        with self.sesiones() as db:
            hecho = db.execute(delete(Conversacion).where(Conversacion.id == id_conversacion,
                                                          Conversacion.id_usuario == id_usuario)).rowcount
            db.commit()
            return hecho > 0

    def borrar_todas(self, id_usuario: int) -> int:
        with self.sesiones() as db:
            borradas = self._borrar_todas(db, id_usuario)
            db.commit()
            return borradas

    @staticmethod
    def _borrar_todas(db, id_usuario: int) -> int:
        return db.execute(delete(Conversacion).where(Conversacion.id_usuario == id_usuario)).rowcount

    # ── Retención ──

    def borrar_vencidos(self) -> tuple[int, int]:
        """Borra los mensajes de más de `retencion_dias` y las conversaciones que quedan sin mensajes. Devuelve
        (mensajes, conversaciones) borrados."""
        with self.sesiones() as db:
            mensajes = db.execute(delete(MensajeChatGuardado)
                                  .where(MensajeChatGuardado.creado_en < self._limite())).rowcount
            vacias = db.execute(delete(Conversacion).where(~exists().where(
                MensajeChatGuardado.id_conversacion == Conversacion.id))).rowcount
            db.commit()
            return mensajes, vacias


_historial: HistorialPostgres | None = None


def get_historial() -> HistorialPostgres:
    """El historial de la aplicación (dependencia de FastAPI; las pruebas la reemplazan)."""
    global _historial
    if _historial is None:
        from core.config import get_settings
        from core.database import SessionLocal

        _historial = HistorialPostgres(SessionLocal, get_settings().HISTORIAL_RETENCION_DIAS)
    return _historial
