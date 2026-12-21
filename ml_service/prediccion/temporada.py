"""
InventAI/o — ML Service: temporada en el pronóstico (INV-81, docs/INV-81-requerimientos.md).

La evaluación preregistrada (`notebooks/preregistro_temporada_2026.json`, `notebooks/21_temporada.py`) confirmó, en la
temporada navideña de 2025, la venta del año anterior como variable del modelo y el piso estacional. Aquí están las
funciones que comparten la evaluación y el servicio, puras y sin I/O:

- la lista de productos estacionales: más de la mitad de las unidades en dos meses seguidos (diciembre y enero cuentan
  como seguidos), sobre el promedio por mes calendario de los años con datos, y vendidos en esos meses en al menos dos
  temporadas (o en todas las que tienen datos, si son menos: la bodega no tiene nov-dic de 2022);
- la venta del año anterior en la ventana objetivo: las mismas fechas menos 364 días (mismo día de la semana), sin dato
  cuando esas fechas empiezan antes de la historia o tienen menos de 10 días hábiles del negocio;
- el crecimiento del negocio: las unidades de los 60 días hábiles hasta el último dato frente a las mismas fechas un año
  antes;
- el piso: en los productos estacionales de la rama intermitente, la mediana y la cantidad de reposición no bajan de
  factor x crecimiento x venta del año anterior (`models/nivel1_temporada.json`).
"""
import math

import numpy as np
import pandas as pd

UMBRAL_ESTACIONAL = 0.5
MIN_TEMPORADAS = 2
MIN_UNIDADES = 30
DESFASE_ANIO = 364               # 52 semanas: conserva el día de la semana
MIN_HABILES_AA = 10              # de los 15 días hábiles de una ventana; INV-80: dos tercios en una más corta
DIAS_CRECIMIENTO = 60


# ── Productos estacionales ───────────────────────────
def estacionales(mensual: pd.DataFrame, meses_con_datos, umbral=UMBRAL_ESTACIONAL, min_temporadas=MIN_TEMPORADAS,
                 min_unidades=MIN_UNIDADES) -> pd.DataFrame:
    """`mensual`: unidades por producto, año y mes (todas las sucursales), solo del periodo de medición.
    `meses_con_datos`: los (año, mes) en que el negocio tiene ventas en ese periodo.
    Devuelve, por producto: el primer mes del par de meses seguidos con más participación, la participación (sobre el
    promedio por mes calendario de los años con datos), las temporadas con venta en ese par, las temporadas con datos de
    ese par, las unidades y si es estacional."""
    columnas = ["mes_inicio", "participacion", "temporadas", "temporadas_con_datos", "unidades", "estacional"]
    if mensual.empty:
        return pd.DataFrame(columns=columnas, index=pd.Index([], name="codigo_item"))
    con_datos = {(int(a), int(m)) for a, m in meses_con_datos}
    anios_por_mes = {m: sum(1 for (_, mm) in con_datos if mm == m) for m in range(1, 13)}
    u = mensual.groupby(["codigo_item", "mes"])["unidades"].sum().unstack(fill_value=0.0)
    u = u.reindex(columns=range(1, 13), fill_value=0.0)
    promedio = u.div(pd.Series({m: max(anios_por_mes[m], 1) for m in range(1, 13)}), axis=1)
    total_prom = promedio.sum(axis=1)
    pares = pd.DataFrame({a: promedio[a] + promedio[a % 12 + 1] for a in range(1, 13)})
    inicio = pares.idxmax(axis=1)
    participacion = pares.max(axis=1) / total_prom.where(total_prom > 0)
    unidades = u.sum(axis=1)
    venta = {(c, int(a), int(m)) for c, a, m, x in mensual[["codigo_item", "anio", "mes", "unidades"]].itertuples(index=False)
             if x > 0}
    anios = sorted({a for (a, _) in con_datos})
    filas = []
    for codigo in u.index:
        a = int(inicio[codigo])
        b = a % 12 + 1
        # una temporada es el par (año s, mes a) y (año s o s+1, mes b): diciembre-enero cruza el año
        temporadas_datos = [s for s in anios if (s, a) in con_datos and (s + (b < a), b) in con_datos]
        temporadas_venta = [s for s in anios if (codigo, s, a) in venta or (codigo, s + (b < a), b) in venta]
        exigidas = min(min_temporadas, max(len(temporadas_datos), 1))
        part = float(participacion[codigo]) if pd.notna(participacion[codigo]) else 0.0
        filas.append(dict(codigo_item=codigo, mes_inicio=a, participacion=part, temporadas=len(temporadas_venta),
                          temporadas_con_datos=len(temporadas_datos), unidades=float(unidades[codigo]),
                          estacional=bool(unidades[codigo] >= min_unidades and part >= umbral
                                          and len(temporadas_venta) >= exigidas)))
    return pd.DataFrame(filas, columns=["codigo_item", *columnas]).set_index("codigo_item")


def codigos_estacionales(mensual: pd.DataFrame, meses_con_datos) -> frozenset:
    t = estacionales(mensual, meses_con_datos)
    return frozenset(t.index[t["estacional"].astype(bool)])


# ── Venta del año anterior ───────────────────────────
def rango_anio_anterior(habiles, inicio, fin, desfase=DESFASE_ANIO, min_habiles=MIN_HABILES_AA):
    """(desde, hasta): las fechas de la ventana [inicio, fin] menos `desfase` días; None si empiezan antes de la historia
    o si en ellas hay menos días hábiles del negocio que el mínimo (un hueco de la bodega no es «no se vendió»).

    El mínimo es `min_habiles` (10, pensado para ventanas de 15 días hábiles) o, en una ventana más corta, dos tercios de sus
    días: INV-80 encontró que una semana (7 días) nunca llegaba a 10 y quedaba siempre sin dato. Con 15 y 30 días sigue en 10."""
    fechas = pd.DatetimeIndex(habiles)
    desde = pd.Timestamp(inicio) - pd.Timedelta(days=desfase)
    hasta = pd.Timestamp(fin) - pd.Timedelta(days=desfase)
    if len(fechas) == 0 or desde < fechas[0]:
        return None
    minimo = min(min_habiles, math.ceil(2 * ((hasta - desde).days + 1) / 3))
    a = int(fechas.searchsorted(desde, side="left"))
    b = int(fechas.searchsorted(hasta, side="right"))
    return (desde, hasta) if b - a >= minimo else None


def venta_en(unidades: pd.Series, rango) -> float:
    """Unidades del par en las fechas del rango (NaN sin rango). `unidades`: venta diaria del par, solo días con venta."""
    if rango is None:
        return float("nan")
    idx = pd.DatetimeIndex(unidades.index)
    return float(unidades.to_numpy(dtype=float)[(idx >= rango[0]) & (idx <= rango[1])].sum())


def acumulada(x: np.ndarray) -> np.ndarray:
    """acum[k] = suma de las filas 0..k-1 (con una fila de ceros al inicio)."""
    return np.vstack([np.zeros((1, x.shape[1])), np.cumsum(x, axis=0)])


def venta_anio_anterior(acum: np.ndarray, habiles, inicio, fin, desfase=DESFASE_ANIO, min_habiles=MIN_HABILES_AA) -> np.ndarray:
    """La venta del año anterior de cada columna de una matriz diaria sobre `habiles` (la de la evaluación y la del
    reentrenamiento), con la misma regla que `rango_anio_anterior`."""
    rango = rango_anio_anterior(habiles, inicio, fin, desfase, min_habiles)
    if rango is None:
        return np.full(acum.shape[1], np.nan)
    fechas = pd.DatetimeIndex(habiles)
    a = int(fechas.searchsorted(rango[0], side="left"))
    b = int(fechas.searchsorted(rango[1], side="right"))
    return acum[b] - acum[a]


# ── Crecimiento y piso ───────────────────────────────
def crecimiento(totales: pd.Series, fecha, dias=DIAS_CRECIMIENTO, desfase=DESFASE_ANIO) -> float:
    """Unidades del negocio en los `dias` días hábiles que terminan en `fecha`, sobre las de las mismas fechas menos
    `desfase` días. `totales`: unidades netas por día hábil. Devuelve 1 si el año anterior no tiene datos suficientes."""
    if totales is None or len(totales) == 0:
        return 1.0
    totales = totales.sort_index()
    hasta = totales.loc[:pd.Timestamp(fecha)]
    if len(hasta) < dias:
        return 1.0
    ventana = hasta.iloc[-dias:]
    desde_aa, hasta_aa = ventana.index[0] - pd.Timedelta(days=desfase), ventana.index[-1] - pd.Timedelta(days=desfase)
    previo = totales.loc[desde_aa:hasta_aa]
    if len(previo) < 0.8 * dias or previo.sum() <= 0:
        return 1.0
    return float(ventana.sum() / previo.sum())


def aplicar_piso(p50, pneg, venta_aa, es_estacional, factor, crec):
    """La mediana y el cuantil de negocio no bajan de factor x crecimiento x venta del año anterior en las filas
    estacionales con venta del año anterior; las demás no cambian. `crec` puede ser un escalar o un arreglo por fila."""
    p50, pneg = np.asarray(p50, dtype=float), np.asarray(pneg, dtype=float)
    piso = factor * np.asarray(crec, dtype=float) * np.asarray(venta_aa, dtype=float)
    aplica = np.asarray(es_estacional, dtype=bool) & np.isfinite(piso)
    piso = np.where(aplica, piso, -np.inf)
    return np.maximum(p50, piso), np.maximum(pneg, piso)


def piso_par(parametros: dict | None, estacionales_: frozenset | None, codigo_item: str, rama: str, venta_aa: float,
             crec: float) -> float | None:
    """El piso de un par, o None si no aplica: sin parámetros de temporada, otra rama, producto no estacional o sin
    venta del año anterior."""
    if not parametros or not estacionales_ or rama != parametros["rama"] or codigo_item not in estacionales_:
        return None
    if venta_aa is None or not np.isfinite(venta_aa):
        return None
    return float(parametros["factor_piso"] * crec * venta_aa)
