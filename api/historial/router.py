"""
InventAI/o — Rutas del historial de conversaciones con Vera (INV-37, docs/INV-37-requerimientos.md).

Para los 3 roles, y cada uno solo con lo suyo: una conversación ajena responde 404, igual que una que no existe. El
gerente no ve las de otros. Lo que se guarda lo decide el chat (POST /api/chat/message), solo con el consentimiento
vigente.
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool

from auth.dependencies import get_current_user
from core.config import get_settings
from historial.repositorio import HistorialPostgres, get_historial
from models.usuario import Usuario
from schemas.historial import (
    Aviso,
    Borradas,
    CambioConsentimiento,
    ConversacionCompleta,
    EstadoConsentimiento,
    ListaConversaciones,
    Responsable,
    ResultadoConsentimiento,
)

router = APIRouter(prefix="/api/chat", tags=["Historial de Vera"])
NO_EXISTE = "La conversación no existe"


def aviso_vigente() -> Aviso:
    s = get_settings()
    return Aviso(version=s.HISTORIAL_VERSION_AVISO, retencion_dias=s.HISTORIAL_RETENCION_DIAS,
                 responsable=Responsable(nombre=s.RESPONSABLE_NOMBRE or None, correo=s.RESPONSABLE_CORREO or None))


@router.get("/consentimiento", response_model=EstadoConsentimiento,
            summary="La decisión del usuario sobre guardar sus conversaciones y el aviso de privacidad vigente")
async def ver_consentimiento(usuario: Usuario = Depends(get_current_user),
                             historial: HistorialPostgres = Depends(get_historial)):
    return {"decision": await run_in_threadpool(historial.consentimiento, usuario.id), "aviso": aviso_vigente()}


@router.put("/consentimiento", response_model=ResultadoConsentimiento,
            summary="Registrar la decisión: guardar o no guardar mis conversaciones",
            description="Cada decisión se agrega con la versión del aviso vigente. Pasar a «No guardar» borra "
                        "todas las conversaciones guardadas del usuario.")
async def cambiar_consentimiento(cambio: CambioConsentimiento, usuario: Usuario = Depends(get_current_user),
                                 historial: HistorialPostgres = Depends(get_historial)):
    aviso = aviso_vigente()
    decision, borradas = await run_in_threadpool(historial.registrar_consentimiento, usuario.id, cambio.aceptado,
                                                 aviso.version)
    return {"decision": decision, "aviso": aviso, "conversaciones_borradas": borradas}


@router.get("/conversaciones", response_model=ListaConversaciones,
            summary="Mis conversaciones guardadas, de la más reciente a la más antigua")
async def listar(usuario: Usuario = Depends(get_current_user), historial: HistorialPostgres = Depends(get_historial)):
    return {"items": await run_in_threadpool(historial.listar, usuario.id)}


@router.get("/conversaciones/{id_conversacion}", response_model=ConversacionCompleta,
            summary="Una conversación mía con sus mensajes vigentes", responses={404: {"description": NO_EXISTE}})
async def ver(id_conversacion: UUID, usuario: Usuario = Depends(get_current_user),
              historial: HistorialPostgres = Depends(get_historial)):
    conversacion = await run_in_threadpool(historial.mensajes, usuario.id, id_conversacion)
    if conversacion is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_EXISTE)
    return conversacion


@router.delete("/conversaciones/{id_conversacion}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Borrar una conversación mía", responses={404: {"description": NO_EXISTE}})
async def borrar(id_conversacion: UUID, usuario: Usuario = Depends(get_current_user),
                 historial: HistorialPostgres = Depends(get_historial)):
    if not await run_in_threadpool(historial.borrar, usuario.id, id_conversacion):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_EXISTE)


@router.delete("/conversaciones", response_model=Borradas, summary="Borrar todas mis conversaciones")
async def borrar_todas(usuario: Usuario = Depends(get_current_user),
                       historial: HistorialPostgres = Depends(get_historial)):
    return {"borradas": await run_in_threadpool(historial.borrar_todas, usuario.id)}
