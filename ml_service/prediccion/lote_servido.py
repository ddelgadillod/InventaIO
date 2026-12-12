"""
InventAI/o — ML Service: el lote de las predicciones servidas (INV-73, guardado semanal; docs/INV-73-requerimientos.md).

Lo que sirve hoy el pronóstico para todos los pares, como la recomendación de transferencias: los productos de la última
foto en las sucursales físicas, con las features a la fecha de la foto y la ventana de 15 días hábiles desde la fecha de
operación. scripts/guardar_predicciones.sh lo pide cada semana a GET /api/predicciones/lote y lo sube al bucket privado de
la bodega; la corrida mensual de la calibración (prediccion/calibracion.py, --guardadas) lo compara con lo vendido cuando
lleguen las ventas de su ventana.

Lleva códigos y sucursales: es dato del negocio. Solo va al bucket privado, nunca al repositorio ni a los registros.
"""
import gzip
import io
from datetime import datetime

import pandas as pd

from prediccion.calibracion import HORIZONTE, cargar_datos, version_modelo
from prediccion.features import HistoriaInsuficiente
from prediccion.operacion import ZONA_BOGOTA, fecha_operacion, ventana
from prediccion.servicio import PronosticadorNivel1

COLUMNAS = ["fecha_guardado", "fecha_datos", "fecha_operacion", "ventana_desde", "ventana_hasta", "codigo_item",
            "sucursal", "rama", "estrato", "q50", "limite", "objetivo", "version_modelo"]


def lote_servido(bodega, modelo_loader, ahora: datetime | None = None) -> pd.DataFrame:
    """Una fila por par con pronóstico; los pares sin historia suficiente no se sirven y no aparecen."""
    datos = cargar_datos(bodega)
    calendario = datos.calendario
    fecha_datos = calendario.ultimo_habil(datos.fecha_inventario)       # como transferencias: los datos a la foto
    operacion = fecha_operacion(calendario, ahora)
    desde, hasta = ventana(calendario, operacion, HORIZONTE)
    pares = [(c, s) for c in sorted(datos.catalogo) for s in datos.sucursales
             if (c, s) in datos.ventas and not datos.ventas[(c, s)].empty]
    solicitudes = [(datos.catalogo[c], s, datos.ventas[(c, s)]) for c, s in pares]
    resultados = PronosticadorNivel1(modelo_loader).pronosticar_lote(solicitudes, calendario, fecha_datos,
                                                                     inicio=operacion)
    estrato_por_par = modelo_loader.get("intermitente").get("estrato_por_par", {})
    comunes = {"fecha_guardado": (ahora or datetime.now(ZONA_BOGOTA)).date().isoformat(),
               "fecha_datos": fecha_datos.date().isoformat(), "fecha_operacion": operacion.date().isoformat(),
               "ventana_desde": desde.date().isoformat(), "ventana_hasta": hasta.date().isoformat(),
               "version_modelo": version_modelo(modelo_loader.modelos_dir)}
    filas = [{**comunes, "codigo_item": c, "sucursal": s, "rama": r.rama, "estrato": estrato_por_par.get((c, s)),
              "q50": r.q50, "limite": r.limite_superior, "objetivo": r.alpha_negocio}
             for (c, s), r in zip(pares, resultados) if not isinstance(r, HistoriaInsuficiente)]
    return pd.DataFrame(filas, columns=COLUMNAS)


def a_csv_gz(tabla: pd.DataFrame) -> bytes:
    """El lote como CSV comprimido, con la fecha de guardado fija (mtime 0) para que el mismo lote dé los mismos bytes."""
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as archivo:
        archivo.write(tabla.to_csv(index=False).encode("utf-8"))
    return buffer.getvalue()
