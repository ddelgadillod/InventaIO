"""
InventAI/o — ML Service: rutas del monitoreo de la calibración (INV-73, docs/INV-73-requerimientos.md).

- GET /api/predicciones/lote: el lote de las predicciones servidas hoy, como CSV comprimido. Lo pide cada semana
  scripts/guardar_predicciones.sh desde dentro del pod, para guardarlo en S3.
- GET /api/calibracion: la calibración del mes evaluado, para la tarjeta de Predicciones. Se calcula en segundo plano
  una vez por versión de los datos y del modelo, y se guarda en memoria.

Los dos los calcula este proceso, que ya tiene los modelos cargados: un segundo proceso con las series de todos los pares
no cabría en el límite de memoria del pod. Por lo mismo comparten un candado y nunca corren a la vez. Como el resto del
servicio, no tienen autenticación propia: es interno, y el Core API solo expone la calibración, al gerente.
"""
import threading
import time

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError

from prediccion.calibracion import calcular, cargar_datos, version_modelo
from prediccion.features import CalendarioInsuficiente
from prediccion.lote_servido import a_csv_gz, lote_servido

router = APIRouter(prefix="/api", tags=["Calibración"])

# El lote y la calibración leen las series de todos los pares: uno a la vez
CANDADO_PESADO = threading.Lock()
ERRORES_BODEGA = (SQLAlchemyError, LookupError, CalendarioInsuficiente)


def _no_disponible(e: Exception, que: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                         detail=f"No se pudo calcular {que}: {type(e).__name__}")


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
        with CANDADO_PESADO:
            tabla = lote_servido(request.app.state.bodega, request.app.state.modelo_loader)
    except ERRORES_BODEGA as e:
        raise _no_disponible(e, "el lote") from e
    return Response(content=a_csv_gz(tabla), media_type="application/gzip",
                    headers={"X-Pares": str(len(tabla))})


class MonitorCalibracion:
    """La calibración del mes evaluado, calculada en segundo plano una vez por clave (la fecha del último dato, la de la
    foto y la huella de los modelos) y guardada en memoria. Si un cálculo falla, no se reintenta con la misma clave
    hasta que pasen `espera_error` segundos: cada visita a Predicciones no debe relanzar un cálculo que va a fallar."""

    def __init__(self, espera_error: float = 900.0, reloj=time.monotonic):
        self.espera_error, self.reloj = espera_error, reloj
        self._estado = threading.Lock()
        self.clave = self.resultado = self.hilo = None
        self.error = None                      # (clave, detalle, cuándo)

    @staticmethod
    def clave_de(bodega, modelo_loader) -> tuple:
        return (bodega.calendario().ultima_fecha, bodega.fecha_inventario(), version_modelo(modelo_loader.modelos_dir))

    def consultar(self, bodega, modelo_loader) -> dict:
        """{"estado_calculo": "listo" | "calculando" | "error", "resultado": ... | None, "detalle": ... | None}."""
        clave = self.clave_de(bodega, modelo_loader)
        with self._estado:
            if self.resultado is not None and self.clave == clave:
                return {"estado_calculo": "listo", "resultado": self.resultado, "detalle": None}
            if self.hilo is not None and self.hilo.is_alive():
                return {"estado_calculo": "calculando", "resultado": None, "detalle": None}
            if self.error is not None and self.error[0] == clave and self.reloj() - self.error[2] < self.espera_error:
                return {"estado_calculo": "error", "resultado": None, "detalle": self.error[1]}
            self.hilo = threading.Thread(target=self._calcular, args=(bodega, modelo_loader, clave),
                                         name="calibracion", daemon=True)
            self.hilo.start()
            return {"estado_calculo": "calculando", "resultado": None, "detalle": None}

    def _calcular(self, bodega, modelo_loader, clave) -> None:
        try:
            with CANDADO_PESADO:
                resultado = calcular(cargar_datos(bodega), modelo_loader)
        except Exception as e:  # noqa: BLE001 -- el error se informa en la respuesta, no tumba el servicio
            with self._estado:
                self.error = (clave, f"{type(e).__name__}: {e}", self.reloj())
            return
        with self._estado:
            self.clave, self.resultado, self.error = clave, resultado, None


@router.get(
    "/calibracion",
    summary="Calibración del pronóstico en el último mes con ventas (INV-73)",
    description="La cobertura del límite de negocio frente al objetivo, por rama y por estrato, con el semáforo de la "
                "regla. La primera consulta tras datos o modelos nuevos lanza el cálculo (alrededor de un minuto) y "
                "responde «calculando»; las siguientes salen de la memoria.",
)
def calibracion(request: Request) -> dict:
    estado = request.app.state
    if getattr(estado, "monitor_calibracion", None) is None:
        estado.monitor_calibracion = MonitorCalibracion()
    try:
        return estado.monitor_calibracion.consultar(estado.bodega, estado.modelo_loader)
    except ERRORES_BODEGA as e:
        raise _no_disponible(e, "la calibración") from e
