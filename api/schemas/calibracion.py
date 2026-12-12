"""
InventAI/o — Esquemas de la calibración del pronóstico (INV-73, tarjeta de Predicciones; docs/INV-73-requerimientos.md).

La respuesta de GET /api/calibracion de ml_service, solo con lo que usa la tarjeta. No lleva datos del negocio: ramas,
estratos, filas, coberturas y fechas.
"""
from typing import Literal

from pydantic import BaseModel, Field

EstadoGrupo = Literal["insuficiente", "dentro", "limite", "fuera"]


class GrupoCalibracion(BaseModel):
    rama: str = Field(description="intermitente, suave_no_perecedero o suave_perecedero")
    estrato: str | None = Field(None, description="cabeza, medio o cola; vacío en la fila de la rama completa")
    filas: int = Field(description="Pares por origen evaluados en el grupo")
    cobertura: float = Field(description="Fracción de filas en las que lo vendido quedó en o bajo el límite de negocio")
    objetivo: float = Field(description="Cobertura que busca la rama según sus costos")
    desvio: float = Field(description="Cobertura menos objetivo")
    estado: EstadoGrupo = Field(description="dentro (desvío de hasta 0,03), limite (hasta 0,05), fuera (más de 0,05) "
                                            "o insuficiente (menos de 200 filas)")


class AccionCalibracion(BaseModel):
    rama: str
    accion: str = Field(description="La acción registrada; nunca toca el modelo")


class OrigenesCalibracion(BaseModel):
    n: int = Field(description="Orígenes evaluados en el mes (uno cada 5 días hábiles)")
    desde: str
    hasta: str
    horizonte: int = Field(description="Días hábiles de la ventana de cada origen")


class ResultadoCalibracion(BaseModel):
    mes_evaluado: str = Field(description="AAAA-MM: el último mes con las ventas completas")
    fecha_datos: str = Field(description="Fecha del último dato de ventas")
    origenes: OrigenesCalibracion
    fuente: Literal["reconstruidas", "guardadas"]
    estado: EstadoGrupo = Field(description="El más grave de los grupos")
    fuera: int = Field(description="Grupos fuera de tolerancia")
    acciones: list[AccionCalibracion]
    grupos: list[GrupoCalibracion]
    calculado_en: str


class CalibracionRespuesta(BaseModel):
    estado_calculo: Literal["listo", "calculando", "error"] = Field(
        description="calculando: el primer cálculo tras datos o modelos nuevos tarda alrededor de un minuto")
    resultado: ResultadoCalibracion | None = None
    detalle: str | None = Field(None, description="Por qué falló el cálculo, si estado_calculo es error")
