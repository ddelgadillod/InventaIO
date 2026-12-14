"""
INV-81 — Funciones de la evaluación preregistrada de la temporada (`preregistro_temporada_2026.json`;
docs/INV-81-requerimientos.md).

Funciones puras, sin I/O, con pruebas sintéticas en `notebooks/tests/test_temporada.py`:
- la lista de productos estacionales con la regla del 50 % en dos meses seguidos que repite, medida solo con las ventas
  anteriores a la temporada y con el promedio por mes de los años con datos (la bodega no tiene nov-dic de 2022);
- la venta del año anterior en la ventana objetivo, sin dato cuando esas fechas caen donde el negocio no tiene ventas
  (la función de la exploración de INV-63 daba 0);
- el crecimiento del negocio y el piso estacional;
- las reglas de selección, de confirmación y del ajuste por estrato (tarea 7).
"""
import numpy as np
import pandas as pd

ALPHA = 0.893
TOLERANCIA_COBERTURA = 0.05
MINIMO_FILAS_ESTRATO = 200
UMBRAL_ESTACIONAL = 0.5
MIN_TEMPORADAS = 2
MIN_UNIDADES = 30
DESFASE_ANIO = 364               # 52 semanas: conserva el día de la semana
MIN_HABILES_AA = 10              # de los 15 días hábiles de una ventana
DIAS_CRECIMIENTO = 60
FACTORES_PISO = (0.5, 0.75, 1.0)


# ── Productos estacionales ───────────────────────────
def estacionales(mensual: pd.DataFrame, meses_con_datos, umbral=UMBRAL_ESTACIONAL, min_temporadas=MIN_TEMPORADAS,
                 min_unidades=MIN_UNIDADES) -> pd.DataFrame:
    """`mensual`: unidades por producto, año y mes (todas las sucursales), solo del periodo de medición.
    `meses_con_datos`: los (año, mes) en que el negocio tiene ventas en ese periodo.
    Devuelve, por producto: el primer mes del par de meses seguidos con más participación, la participación (sobre el
    promedio por mes calendario de los años con datos), las temporadas con venta en ese par, las temporadas con datos de
    ese par, las unidades y si es estacional."""
    con_datos = set(meses_con_datos)
    anios_por_mes = {m: sum(1 for (a, mm) in con_datos if mm == m) for m in range(1, 13)}
    u = mensual.groupby(["codigo_item", "mes"])["unidades"].sum().unstack(fill_value=0.0)
    u = u.reindex(columns=range(1, 13), fill_value=0.0)
    promedio = u.div(pd.Series({m: max(anios_por_mes[m], 1) for m in range(1, 13)}), axis=1)
    total_prom = promedio.sum(axis=1)
    pares = pd.DataFrame({a: promedio[a] + promedio[a % 12 + 1] for a in range(1, 13)})
    inicio = pares.idxmax(axis=1)
    participacion = pares.max(axis=1) / total_prom.where(total_prom > 0)
    unidades = u.sum(axis=1)
    venta = {(c, a, m) for c, a, m, x in mensual[["codigo_item", "anio", "mes", "unidades"]].itertuples(index=False) if x > 0}
    filas = []
    for codigo in u.index:
        a = int(inicio[codigo])
        b = a % 12 + 1
        # una temporada es el par (año s, mes a) y (año s o s+1, mes b): diciembre-enero cruza el año
        anios = sorted({anio for (anio, _) in con_datos})
        temporadas_datos = [s for s in anios if (s, a) in con_datos and (s + (b < a), b) in con_datos]
        temporadas_venta = [s for s in anios if (codigo, s, a) in venta or (codigo, s + (b < a), b) in venta]
        exigidas = min(min_temporadas, max(len(temporadas_datos), 1))
        filas.append(dict(codigo_item=codigo, mes_inicio=a, participacion=float(participacion[codigo]),
                          temporadas=len(temporadas_venta), temporadas_con_datos=len(temporadas_datos),
                          unidades=float(unidades[codigo]),
                          estacional=bool(unidades[codigo] >= min_unidades and participacion[codigo] >= umbral
                                          and len(temporadas_venta) >= exigidas)))
    return pd.DataFrame(filas).set_index("codigo_item")


# ── Venta del año anterior ───────────────────────────
def acumulada(x: np.ndarray) -> np.ndarray:
    """acum[k] = suma de las filas 0..k-1 (con una fila de ceros al inicio)."""
    return np.vstack([np.zeros((1, x.shape[1])), np.cumsum(x, axis=0)])


def venta_anio_anterior(acum: np.ndarray, habiles: pd.DatetimeIndex, inicio, fin, desfase=DESFASE_ANIO,
                        min_habiles=MIN_HABILES_AA) -> np.ndarray:
    """Venta de cada columna en [inicio - desfase, fin - desfase]. Sin dato (NaN) si en esas fechas hay menos de
    `min_habiles` días hábiles del negocio: antes de la historia o en un hueco de la bodega."""
    fechas = pd.DatetimeIndex(habiles).values
    if pd.Timestamp(inicio) - pd.Timedelta(days=desfase) < pd.Timestamp(fechas[0]):
        return np.full(acum.shape[1], np.nan)        # como la exploración: antes de la historia no hay dato
    a = int(np.searchsorted(fechas, np.datetime64(pd.Timestamp(inicio) - pd.Timedelta(days=desfase)), side="left"))
    b = int(np.searchsorted(fechas, np.datetime64(pd.Timestamp(fin) - pd.Timedelta(days=desfase)), side="right"))
    if b - a < min_habiles:
        return np.full(acum.shape[1], np.nan)
    return acum[b] - acum[a]


def crecimiento(totales: pd.Series, fecha, dias=DIAS_CRECIMIENTO, desfase=DESFASE_ANIO) -> float:
    """Unidades del negocio en los `dias` días hábiles que terminan en `fecha`, sobre las de las mismas fechas menos
    `desfase` días. `totales`: unidades netas por día hábil. Devuelve 1 si el año anterior no tiene datos suficientes."""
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


# ── Reglas ───────────────────────────────────────────
def regla_seleccion(comparaciones):
    """Elige entre V, F y VF según el preregistro. `comparaciones`: una fila por candidato con id, costo_est (costo de
    los estacionales), est_ic_bajo (mejora de ese costo frente a P0), resto_ic_alto (mejora del costo del resto) y
    cobertura (de la rama). Gana el de menor costo de los estacionales entre los que cumplen; si ninguno, P0."""
    t = pd.DataFrame(comparaciones).copy()
    t["cumple_estacionales"] = t["est_ic_bajo"] > 0
    t["cumple_resto"] = t["resto_ic_alto"] >= 0
    t["cumple_cobertura"] = (t["cobertura"] - ALPHA).abs() <= TOLERANCIA_COBERTURA
    t["elegible"] = t["cumple_estacionales"] & t["cumple_resto"] & t["cumple_cobertura"]
    elegibles = t[t["elegible"]]
    elegido = "P0" if elegibles.empty else str(elegibles.sort_values("costo_est").iloc[0]["id"])
    return elegido, t


def reglas_confirmacion(est_ic_bajo, resto_ic_alto, cobertura):
    """E1 a E3 de la confirmación."""
    e = {"E1": bool(est_ic_bajo > 0), "E2": bool(resto_ic_alto >= 0), "E3": bool(abs(cobertura - ALPHA) <= TOLERANCIA_COBERTURA)}
    return e, all(e.values())


def regla_ajuste_estratos(coberturas: dict, filas: dict, costo_ic_alto: float):
    """Tarea 7: entra si la cabeza queda en el margen, ningún otro estrato con al menos 200 filas sale de él y el costo
    de la rama no empeora. `coberturas` y `filas`: por estrato, con el ajuste nuevo."""
    dentro = {e: abs(c - ALPHA) <= TOLERANCIA_COBERTURA for e, c in coberturas.items()}
    cabeza = dentro.get("cabeza", False)
    otros = all(dentro[e] for e in coberturas if e != "cabeza" and filas.get(e, 0) >= MINIMO_FILAS_ESTRATO)
    d = {"cabeza_en_margen": bool(cabeza), "otros_en_margen": bool(otros), "costo_no_empeora": bool(costo_ic_alto >= 0)}
    return d, all(d.values())
