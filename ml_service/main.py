"""
InventAI/o — ML Service
INV-20: microservicio de predicción de demanda Nivel 1 (modelos de
INV-17). Carga los modelos LOCALMENTE desde models/*.joblib al arrancar
-- no depende del servidor MLflow en runtime (ver docs/INV-20-ml-service.md).
Desde el fix de la bodega, los datos de cada predicción salen de la bodega
de datos en Postgres (esquema dw), no de un extracto local.
"""
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from compras.politicas import cargar_politicas_compras
from compras.router import router as compras_router
from core.config import get_settings
from core.database import crear_engine
from core.modelo_loader import ModeloLoader
from prediccion.bodega import BodegaPostgres
from prediccion.operacion import fecha_operacion
from prediccion.router import router as prediccion_router
from prediccion.router_calibracion import router as calibracion_router
from prediccion.servicio import PronosticadorNivel1
from transferencias.politicas import cargar_politicas
from transferencias.router import router as transferencias_router

settings = get_settings()
logger = logging.getLogger("inventaio.ml")


def precalentar_temporada(bodega) -> None:
    try:
        bodega.calendario()
    except Exception as e:                    # la bodega puede no estar lista al arrancar
        logger.warning("No se precalculó la temporada (la calcula la primera petición): %s", type(e).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    loader = ModeloLoader(Path(settings.MODELOS_DIR))
    loader.cargar_todos()
    app.state.modelo_loader = loader
    # INV-22: la recomendación de transferencias pronostica con los mismos
    # modelos, en el mismo proceso. Políticas inválidas: el servicio no arranca.
    app.state.pronosticador = PronosticadorNivel1(loader)
    app.state.politicas = cargar_politicas(settings.POLITICAS_TRANSFERENCIAS_PATH)
    # INV-21: compras, sobre el balance de transferencias; mismo criterio.
    app.state.politicas_compras = cargar_politicas_compras(settings.POLITICAS_COMPRAS_PATH)
    # El engine no abre conexiones hasta la primera consulta: el servicio
    # arranca aunque Postgres todavía no esté listo (/api/health lo reporta).
    engine = crear_engine(settings.DATABASE_URL)
    app.state.bodega = BodegaPostgres(engine, cache_segundos=settings.CACHE_CALENDARIO_SEGUNDOS)
    # INV-81: la temporada (totales del negocio y estacionales) se precalcula en segundo plano, para que el primer
    # pronóstico no la espere; si la bodega todavía no responde, la calcula la primera petición
    threading.Thread(target=precalentar_temporada, args=(app.state.bodega,), name="temporada", daemon=True).start()
    yield
    engine.dispose()


def rutas_de_documentacion(entorno: str) -> dict:
    """INV-41 (D10): la documentación interactiva y el OpenAPI solo con ENTORNO=desarrollo, como en el Core API. El
    servicio es interno y nadie la usa fuera de desarrollo."""
    if entorno != "desarrollo":
        return {"docs_url": None, "redoc_url": None, "openapi_url": None}
    return {"docs_url": "/api/docs", "redoc_url": "/api/redoc", "openapi_url": "/api/openapi.json"}


app = FastAPI(
    title="InventAI/o ML Service",
    description=(
        "Microservicio de predicción de demanda (Nivel 1) sobre los "
        "modelos entrenados en INV-17, con datos de la bodega (Postgres), "
        "recomendación de transferencias entre sucursales (INV-22) y de "
        "compras a proveedor (INV-21)."
    ),
    # La versión del producto (desde v2.1.0 es la misma en todos los servicios): scripts/version.py
    version="5.0.0",
    **rutas_de_documentacion(settings.ENTORNO),
    lifespan=lifespan,
)

# INV-66 (H5): sin CORS. El servicio es interno: solo lo llama el Core API, nunca un navegador

app.include_router(prediccion_router)
app.include_router(transferencias_router)
app.include_router(compras_router)
app.include_router(calibracion_router)


def _version(politicas) -> dict:
    return {"version": politicas.version, "fecha": politicas.fecha.isoformat()}


@app.get("/api/health", tags=["Health"])
def health():
    loader: ModeloLoader = app.state.modelo_loader
    bodega_ok = app.state.bodega.disponible()
    # INV-23: la foto y las versiones de políticas son la clave de la caché del Core API
    fecha = fecha_datos = operacion = None
    if bodega_ok:
        try:
            fecha = app.state.bodega.fecha_inventario().date().isoformat()
            calendario = app.state.bodega.calendario(temporada=False)     # INV-81: la salud nunca espera la temporada
            fecha_datos = calendario.ultima_fecha.date().isoformat()
            operacion = fecha_operacion(calendario).date().isoformat()
        except Exception:
            fecha = fecha_datos = operacion = None
    return {
        "status": "ok" if bodega_ok else "degradado",
        "service": "inventaio-ml-service",
        "version": app.version,
        "modelos_cargados": loader.ramas_cargadas,
        "bodega": "ok" if bodega_ok else "sin conexión",
        "fecha_inventario": fecha,
        "fecha_datos": fecha_datos,             # INV-62: último día con ventas
        "fecha_operacion": operacion,           # INV-62: fecha desde la que se pronostica
        "politicas": {"inv21": _version(app.state.politicas_compras), "inv22": _version(app.state.politicas)},
    }
