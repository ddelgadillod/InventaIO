"""
InventAI/o — ML Service: rutas del monitoreo de la calibración (INV-73, docs/INV-73-requerimientos.md).

- GET /api/predicciones/lote: el lote de las predicciones servidas hoy, como CSV comprimido. Lo pide cada semana
  scripts/guardar_predicciones.sh desde dentro del pod, para guardarlo en S3. Lo calcula este proceso, que ya tiene los
  modelos cargados: un segundo proceso con las series de todos los pares no cabría en el límite de memoria del pod.

Como el resto del servicio, no tiene autenticación propia: es interno y el Core API no expone esta ruta.
"""
from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError

from prediccion.features import CalendarioInsuficiente
from prediccion.lote_servido import a_csv_gz, lote_servido

router = APIRouter(prefix="/api", tags=["Calibración"])


@router.get(
    "/predicciones/lote",
    summary="Lote de las predicciones servidas hoy (CSV comprimido)",
    description="Uso interno (INV-73): lo guarda cada semana la máquina de producción, para medir la calibración con lo "
                "vendido cuando lleguen las ventas de su ventana.",
    response_class=Response,
    responses={200: {"content": {"application/gzip": {}}}},
)
def predicciones_lote(request: Request) -> Response:
    try:
        tabla = lote_servido(request.app.state.bodega, request.app.state.modelo_loader)
    except (SQLAlchemyError, LookupError, CalendarioInsuficiente) as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail=f"No se pudo calcular el lote: {type(e).__name__}") from e
    return Response(content=a_csv_gz(tabla), media_type="application/gzip",
                    headers={"X-Pares": str(len(tabla))})
