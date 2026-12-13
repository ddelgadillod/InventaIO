"""
InventAI/o — Core API
FastAPI application entry point.
"""
import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from admin.recordatorios import router as recordatorios_router
from admin.router import router as admin_router
from alertas.router import router as alertas_router
from alertas.router_ml import router as alertas_ml_router
from auth.router import router as auth_router
from chat.router import router as chat_router
from consulta.router import router as consulta_router
from core.config import get_settings
from historial.repositorio import get_historial
from historial.retencion import borrar_periodicamente
from historial.router import router as historial_router
from inventario.router import router as inventario_router
from ml.calibracion import router as calibracion_router
from ml.prediccion import router as prediccion_router
from ml.router import router as ml_router
from notificaciones.router import router as notificaciones_router
from push.router import router as push_router
from reportes.router import router as reportes_router


def rutas_de_documentacion(entorno: str) -> dict:
    """INV-41 (D10): la documentación interactiva y el OpenAPI solo con ENTORNO=desarrollo. En staging y en producción
    nadie la usa, y la página de /api/docs ni carga (trae sus scripts de un CDN que la CSP bloquea). El OpenAPI
    sigue versionado en api/tests/postman/."""
    if entorno != "desarrollo":
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/api/docs", "redoc_url": "/api/redoc", "openapi_url": "/api/openapi.json"}


@asynccontextmanager
async def lifespan(_aplicacion: FastAPI):
    """INV-37: el borrado por plazo del historial de Vera, al arrancar y cada HISTORIAL_BORRADO_HORAS."""
    s = get_settings()
    tarea = None
    if s.HISTORIAL_BORRADO_AUTOMATICO:
        tarea = asyncio.create_task(borrar_periodicamente(get_historial(), s.HISTORIAL_BORRADO_HORAS))
    yield
    if tarea is not None:
        tarea.cancel()
        with suppress(asyncio.CancelledError):
            await tarea


app = FastAPI(
    title="InventAI/o API",
    description=(
        "API del sistema inteligente de consulta y gestión logística "
        "para distribuidores de abarrotes."
    ),
    # La versión del producto: la escribe scripts/version.py desde VERSION
    version="4.1.0",
    **rutas_de_documentacion(get_settings().ENTORNO),
    lifespan=lifespan,
)


def configurar_cors(aplicacion: FastAPI, origenes: list[str]) -> None:
    """INV-66 (H5): CORS solo para los orígenes de CORS_ORIGENES. Sin ellos no hace falta: el navegador llega
    por el mismo origen (proxy de Vite o Nginx). El token va en Authorization, así que sin credenciales."""
    if origenes:
        aplicacion.add_middleware(CORSMiddleware, allow_origins=origenes, allow_methods=["*"], allow_headers=["*"])


configurar_cors(app, get_settings().ORIGENES_CORS)

# Routers
app.include_router(auth_router)
app.include_router(consulta_router)
app.include_router(inventario_router)
app.include_router(alertas_router)
app.include_router(alertas_ml_router)
app.include_router(reportes_router)
app.include_router(ml_router)
app.include_router(prediccion_router)
app.include_router(calibracion_router)
app.include_router(chat_router)
app.include_router(historial_router)
# INV-39 (H4a): el panel de usuarios del gerente
app.include_router(admin_router)
# INV-39 (H4b): los recordatorios del gerente y las notificaciones de cada persona
app.include_router(recordatorios_router)
app.include_router(notificaciones_router)
app.include_router(push_router)


@app.get("/api/health", tags=["Health"])
def health():
    """Health check endpoint. INV-34 (B17): con el commit de la imagen, para saber qué corre en staging."""
    return {"status": "ok", "service": "inventaio-api", "version": app.version,
            "commit": get_settings().INVENTAIO_COMMIT[:7]}
