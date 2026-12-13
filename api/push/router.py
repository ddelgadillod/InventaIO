"""
InventAI/o — Suscripción a las notificaciones push (INV-71, docs/INV-71-requerimientos.md), para los 3 roles.

Cada dispositivo se suscribe por separado desde Mi cuenta. Sin la clave VAPID configurada, la clave pública y la
suscripción responden 503: el resto de la aplicación sigue igual.
"""
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.concurrency import run_in_threadpool

from auth.dependencies import get_current_user
from models.usuario import Usuario
from push.envio import EmisorPush
from push.servicio import get_emisor
from schemas.push import ClavePublica, Dispositivos, SuscripcionBaja, SuscripcionNueva

router = APIRouter(prefix="/api/push", tags=["Notificaciones push"])
SIN_PUSH = "Las notificaciones push no están configuradas en este ambiente"

_suscripciones = None


def get_suscripciones():
    """Las suscripciones de la aplicación (dependencia de FastAPI; las pruebas la reemplazan)."""
    global _suscripciones
    if _suscripciones is None:
        from core.database import SessionLocal
        from push.repositorio import SuscripcionesPostgres

        _suscripciones = SuscripcionesPostgres(SessionLocal)
    return _suscripciones


def emisor_requerido(emisor: EmisorPush | None = Depends(get_emisor)) -> EmisorPush:
    if emisor is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, SIN_PUSH)
    return emisor


@router.get("/clave", response_model=ClavePublica, summary="La clave pública para suscribirse",
            responses={503: {"description": SIN_PUSH}})
def clave(_: Usuario = Depends(get_current_user), emisor: EmisorPush = Depends(emisor_requerido)):
    return {"clave_publica": emisor.publica}


@router.get("/suscripciones", response_model=Dispositivos, summary="Cuántos dispositivos míos reciben notificaciones")
async def mis_dispositivos(usuario: Usuario = Depends(get_current_user), suscripciones=Depends(get_suscripciones)):
    return {"dispositivos": await run_in_threadpool(suscripciones.contar, usuario.id)}


@router.post("/suscripciones", response_model=Dispositivos, status_code=status.HTTP_201_CREATED,
             summary="Recibir notificaciones en este dispositivo",
             description="Guarda la suscripción del navegador (la misma dirección se actualiza y pasa a quien la "
                         "guarda). Solo se aceptan direcciones de los servicios de push conocidos (422 si no).",
             responses={503: {"description": SIN_PUSH}})
async def suscribir(nueva: SuscripcionNueva, usuario: Usuario = Depends(get_current_user),
                    _: EmisorPush = Depends(emisor_requerido), suscripciones=Depends(get_suscripciones)):
    await run_in_threadpool(suscripciones.guardar, usuario.id, nueva.endpoint, nueva.keys.p256dh, nueva.keys.auth)
    return {"dispositivos": await run_in_threadpool(suscripciones.contar, usuario.id)}


@router.delete("/suscripciones", status_code=status.HTTP_204_NO_CONTENT,
               summary="Dejar de recibir notificaciones en este dispositivo",
               description="Borra la suscripción propia con esa dirección; si no existe, no pasa nada.")
async def dar_de_baja(baja: SuscripcionBaja, usuario: Usuario = Depends(get_current_user),
                      suscripciones=Depends(get_suscripciones)):
    await run_in_threadpool(suscripciones.borrar, usuario.id, baja.endpoint)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
