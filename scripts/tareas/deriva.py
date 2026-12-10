#!/usr/bin/env python3
"""
InventAI/o — Deriva de los datos y del objetivo para la máquina de tareas (INV-69, tarea 14).

    python scripts/tareas/deriva.py --dw <carpeta del DW en CSV> --salida deriva.json [--publicar] [--simular 1.6]

Compara la ventana actual (las últimas 8 semanas con ventas) con la de referencia (las 52 semanas anteriores) con el
índice de estabilidad de la población (PSI), en cinco variables:

| Variable | Tipo | Qué mide |
| --- | --- | --- |
| unidades_dia | objetivo | Unidades vendidas por día de cada par producto-sucursal: lo que pronostica el modelo |
| precio_unitario | numérica | El precio de cada línea de venta |
| sucursal | categórica | La participación de cada sucursal en las unidades |
| categoria | categórica | La participación de cada categoría en las unidades |
| en_promocion | categórica | La proporción de líneas en promoción |

Niveles: estable por debajo de 0,1, moderada hasta 0,25 y fuerte por encima. Con --publicar manda a CloudWatch
(espacio InventAIo/Tareas) el PSI máximo (DerivaPSIMaxima, la métrica de la alarma de infra/produccion/tareas.tf) y el
del objetivo (DerivaObjetivoPSI). --simular multiplica las unidades de la ventana actual por ese factor: es la prueba de
que la alarma avisa (caso de prueba «Deriva simulada»).

Evidently no se usa: su versión 0.7.23 no importa con pandas 3.1 (9-dic), así que el PSI es propio, con la misma
definición. El JSON solo lleva los PSI, los niveles, las fechas de las ventanas y el número de filas: nada del negocio.
"""
import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEMANAS_ACTUAL = 8
SEMANAS_REFERENCIA = 52
CUANTILES = 10
# Las unidades por día son casi siempre 1, 2 o 3: con cuantiles los cortes se juntan y el PSI no ve nada. Tramos fijos
TRAMOS_UNIDADES = [-np.inf, 1, 2, 3, 5, 10, 20, np.inf]
EPSILON = 1e-4
MODERADA, FUERTE = 0.1, 0.25
ESPACIO = "InventAIo/Tareas"


def psi(referencia: np.ndarray, actual: np.ndarray) -> float:
    """PSI de dos distribuciones de proporciones con las mismas categorías."""
    r = np.clip(np.asarray(referencia, dtype=float), EPSILON, None)
    a = np.clip(np.asarray(actual, dtype=float), EPSILON, None)
    r, a = r / r.sum(), a / a.sum()
    return float(np.sum((a - r) * np.log(a / r)))


def psi_numerica(referencia: pd.Series, actual: pd.Series, cuantiles: int = CUANTILES) -> float:
    """Cortes en los cuantiles de la referencia; los valores repetidos se juntan en un solo tramo."""
    cortes = np.unique(np.quantile(referencia.to_numpy(dtype=float), np.linspace(0, 1, cuantiles + 1)))
    if len(cortes) < 2:
        return 0.0
    cortes[0], cortes[-1] = -np.inf, np.inf
    r = np.histogram(referencia, bins=cortes)[0]
    a = np.histogram(actual, bins=cortes)[0]
    return psi(r, a)


def psi_conteo(referencia: pd.Series, actual: pd.Series, tramos=TRAMOS_UNIDADES) -> float:
    return psi(np.histogram(referencia, bins=tramos)[0], np.histogram(actual, bins=tramos)[0])


def psi_categorica(referencia: pd.Series, actual: pd.Series, pesos_r=None, pesos_a=None) -> float:
    r = (pesos_r if pesos_r is not None else pd.Series(1.0, index=referencia.index)).groupby(referencia).sum()
    a = (pesos_a if pesos_a is not None else pd.Series(1.0, index=actual.index)).groupby(actual).sum()
    categorias = r.index.union(a.index)
    return psi(r.reindex(categorias, fill_value=0).to_numpy(), a.reindex(categorias, fill_value=0).to_numpy())


def nivel(valor: float) -> str:
    return "fuerte" if valor > FUERTE else "moderada" if valor > MODERADA else "estable"


def leer(dw: Path) -> pd.DataFrame:
    columnas = ["codigo_item", "sucursal", "fecha", "cantidad", "valor_unitario", "en_promocion", "es_devolucion"]
    ventas = pd.read_csv(dw / "fact_ventas.csv", usecols=columnas, dtype={"codigo_item": str, "sucursal": str},
                         parse_dates=["fecha"], encoding="utf-8-sig")
    ventas = ventas[~ventas["es_devolucion"].astype(str).str.lower().eq("true")]
    productos = pd.read_csv(dw / "dim_producto.csv", usecols=["codigo_item", "categoria"], dtype=str,
                            encoding="utf-8-sig")
    return ventas.merge(productos, on="codigo_item", how="left").fillna({"categoria": "sin categoría"})


def ventanas(ventas: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    fin = ventas["fecha"].max()
    inicio_actual = fin - timedelta(weeks=SEMANAS_ACTUAL) + timedelta(days=1)
    inicio_ref = inicio_actual - timedelta(weeks=SEMANAS_REFERENCIA)
    actual = ventas[ventas["fecha"] >= inicio_actual]
    referencia = ventas[(ventas["fecha"] >= inicio_ref) & (ventas["fecha"] < inicio_actual)]
    fechas = {"referencia": [str(inicio_ref.date()), str((inicio_actual - timedelta(days=1)).date())],
              "actual": [str(inicio_actual.date()), str(fin.date())]}
    return referencia, actual, fechas


def calcular(ventas: pd.DataFrame, simular: float | None = None) -> dict:
    referencia, actual, fechas = ventanas(ventas)
    if simular:
        actual = actual.assign(cantidad=actual["cantidad"] * simular)
    diaria = lambda v: v.groupby(["fecha", "sucursal", "codigo_item"])["cantidad"].sum()  # noqa: E731
    variables = {
        "unidades_dia": psi_conteo(diaria(referencia), diaria(actual)),
        "precio_unitario": psi_numerica(referencia["valor_unitario"], actual["valor_unitario"]),
        "sucursal": psi_categorica(referencia["sucursal"], actual["sucursal"],
                                   referencia["cantidad"], actual["cantidad"]),
        "categoria": psi_categorica(referencia["categoria"], actual["categoria"],
                                    referencia["cantidad"], actual["cantidad"]),
        "en_promocion": psi_categorica(referencia["en_promocion"].astype(str), actual["en_promocion"].astype(str)),
    }
    maxima = max(variables, key=variables.get)
    return {
        "ventanas": fechas,
        "filas": {"referencia": int(len(referencia)), "actual": int(len(actual))},
        "simulada": simular,
        "variables": {k: {"psi": round(v, 4), "nivel": nivel(v)} for k, v in variables.items()},
        "psi_maxima": round(variables[maxima], 4),
        "variable_maxima": maxima,
        "nivel": nivel(variables[maxima]),
    }


def publicar(resultado: dict, region: str) -> None:
    import boto3

    metricas = [
        {"MetricName": "DerivaPSIMaxima", "Value": resultado["psi_maxima"], "Unit": "None"},
        {"MetricName": "DerivaObjetivoPSI", "Value": resultado["variables"]["unidades_dia"]["psi"], "Unit": "None"},
    ]
    boto3.client("cloudwatch", region_name=region).put_metric_data(Namespace=ESPACIO, MetricData=metricas)


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--dw", type=Path, required=True, help="carpeta del DW en CSV (salida del ETL)")
    a.add_argument("--salida", type=Path, required=True, help="el JSON con el resultado")
    a.add_argument("--publicar", action="store_true", help="manda las métricas a CloudWatch")
    a.add_argument("--simular", type=float, help="multiplica las unidades de la ventana actual (prueba de la alarma)")
    a.add_argument("--region", default="us-east-2")
    args = a.parse_args(argv)
    resultado = calcular(leer(args.dw), args.simular)
    args.salida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.publicar:
        publicar(resultado, args.region)
    detalle = ", ".join(f"{k} {v['psi']:.3f}" for k, v in resultado["variables"].items())
    print(f"Deriva {resultado['nivel']}: PSI máximo {resultado['psi_maxima']:.3f} ({resultado['variable_maxima']}); "
          f"{detalle}{' · simulada x' + str(args.simular) if args.simular else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
