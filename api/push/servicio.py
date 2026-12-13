"""
InventAI/o — Qué se envía por push y a quién (INV-71, docs/INV-71-requerimientos.md).

- El recordatorio del gerente, al crearlo: su título y su mensaje (recortado a 180 caracteres), con su enlace.
- El resumen diario: «Tienes N alertas críticas en …», con el alcance del usuario y el enlace a Alertas.

Cada envío deja una línea con los conteos (enviadas, vencidas y fallidas), nunca el texto.
"""
import logging
from functools import lru_cache

from core.config import get_settings
from push.envio import EmisorPush

LARGO_CUERPO = 180

log = logging.getLogger("inventaio.push")
if not log.handlers:
    _manejador = logging.StreamHandler()
    _manejador.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_manejador)
    log.setLevel(logging.INFO)


@lru_cache
def get_emisor() -> EmisorPush | None:
    """El emisor con la clave VAPID de la configuración, o None si no hay (o no sirve): sin push, el resto sigue."""
    s = get_settings()
    if not s.VAPID_CLAVE_PRIVADA:
        return None
    contacto = s.VAPID_CONTACTO or (f"https://{s.DOMINIO}" if s.DOMINIO else "https://localhost")
    try:
        return EmisorPush(s.VAPID_CLAVE_PRIVADA, contacto, ttl_s=s.PUSH_TTL_S, timeout_s=s.PUSH_TIMEOUT_S)
    except ValueError as e:
        log.warning("push: la clave VAPID no sirve (%s); no se envían notificaciones", type(e).__name__)
        return None


def recortar(texto: str, largo: int = LARGO_CUERPO) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= largo else texto[:largo - 1].rstrip() + "…"


def datos_recordatorio(titulo: str, mensaje: str, enlace: str | None) -> dict:
    return {"titulo": titulo, "cuerpo": recortar(mensaje), "enlace": enlace or "/", "etiqueta": "recordatorio"}


def datos_resumen(criticas: int, ubicacion: str) -> dict:
    alertas = "1 alerta crítica" if criticas == 1 else f"{criticas:,} alertas críticas".replace(",", ".")
    return {"titulo": "InventAI/o", "cuerpo": f"Tienes {alertas} en {ubicacion}", "enlace": "/alertas",
            "etiqueta": "resumen-alertas"}


def notificar(repositorio, emisor: EmisorPush, ids_usuarios: list[int], datos: dict, motivo: str) -> dict:
    """Envía `datos` a cada dispositivo suscrito de esos usuarios. Borra las suscripciones vencidas."""
    entregadas, vencidas, fallidas = [], [], 0
    for suscripcion in repositorio.de_usuarios(ids_usuarios):
        envio = emisor.enviar(suscripcion, datos)
        if envio.entregado:
            entregadas.append(suscripcion["id"])
        elif envio.vencida:
            vencidas.append(suscripcion["id"])
        else:
            fallidas += 1
    repositorio.marcar_envio(entregadas)
    repositorio.quitar(vencidas)
    conteo = {"enviadas": len(entregadas), "vencidas": len(vencidas), "fallidas": fallidas}
    log.info("push %s: %d enviadas, %d vencidas borradas, %d fallidas", motivo, *conteo.values())
    return conteo


def notificar_recordatorio(ids_usuarios: list[int], titulo: str, mensaje: str, enlace: str | None) -> None:
    """La tarea en segundo plano del recordatorio: corre después de responder al gerente, con su propia sesión. Un
    fallo se registra y no afecta al recordatorio, que ya quedó dentro de la aplicación."""
    emisor = get_emisor()
    if emisor is None:
        return
    from core.database import SessionLocal
    from push.repositorio import SuscripcionesPostgres

    try:
        notificar(SuscripcionesPostgres(SessionLocal), emisor, ids_usuarios,
                  datos_recordatorio(titulo, mensaje, enlace), "recordatorio")
    except Exception as e:  # noqa: BLE001 -- el recordatorio ya está guardado: el push es un extra
        log.warning("push recordatorio: falló (%s)", type(e).__name__)
