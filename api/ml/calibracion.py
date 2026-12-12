"""
InventAI/o — Calibración del pronóstico (INV-73, tarjeta de Predicciones; docs/INV-73-requerimientos.md).

GET /api/ml/calibracion, solo para el gerente: la cobertura del pronóstico frente a su objetivo en el último mes con
ventas, por rama y estrato, que calcula y guarda en memoria ml_service (GET /api/calibracion). Son cifras globales, sin
detalle por sucursal. Sin caché propia: la de ml_service ya responde al instante después del primer cálculo.
"""
from fastapi import APIRouter, Depends

from auth.dependencies import require_role
from ml.cliente import ClienteML, get_cliente_ml
from models.usuario import Usuario
from schemas.calibracion import CalibracionRespuesta

router = APIRouter(prefix="/api/ml", tags=["Calibración"])
solo_gerente = require_role(["gerente"])


@router.get(
    "/calibracion",
    response_model=CalibracionRespuesta,
    summary="Calibración del pronóstico en el último mes con ventas (solo gerente)",
    description=(
        "La cobertura del límite de negocio frente al objetivo de cada rama del modelo, por rama y por estrato de "
        "volumen, con el semáforo de la regla: dentro (desvío de hasta 0,03), en el límite (hasta 0,05), fuera (más "
        "de 0,05) o insuficiente (menos de 200 filas). La primera consulta tras datos o modelos nuevos responde "
        "estado_calculo=calculando y el cálculo tarda alrededor de un minuto; después, listo. Errores: 401 token "
        "inválido; 403 sin token o rol distinto de gerente; 503 ml_service o la bodega no disponibles; 504 "
        "ml_service no respondió a tiempo."
    ),
)
def calibracion(_: Usuario = Depends(solo_gerente), cliente: ClienteML = Depends(get_cliente_ml)):
    return cliente.calibracion()
