"""
INV-75 — Funciones de la evaluación preregistrada de los días de pago (`preregistro_dias_de_pago_2026.json`;
docs/INV-75-requerimientos.md).

Funciones puras, sin I/O, con pruebas sintéticas en `notebooks/tests/test_dias_de_pago.py`:
- las marcas de calendario de los días de pago: la primera semana del mes, el día de pago de quincena (el 15 y el
  último día del mes, o el día bancario anterior) y el periodo de prima (de dw.dim_tiempo);
- las variables del candidato B: la fracción de los días hábiles de la ventana objetivo con cada marca;
- la estimación de los tramos del mes del candidato A: la regresión conjunta del notebook 03 (MCO sobre el log de la
  venta diaria del negocio con día de la semana, tendencia y todas las banderas), con sus intervalos;
- los eventos de calendario de A: los vigentes sin los tramos del mes de siempre, más los tramos reestimados que
  cumplen la regla del notebook 03 (intervalo que no cruza 1,0);
- la regla de selección con la condición del último periodo.
"""
import numpy as np
import pandas as pd
from scipy import stats

ALPHA = 0.893
TOLERANCIA_COBERTURA = 0.05
MESES_ORDINARIOS = list(range(2, 12))          # febrero a noviembre, como el notebook 03
DIAS_PRIMERA_SEMANA = (1, 7)

# Los tramos del mes que reestima A: (nombre, día desde, día hasta), solo en meses ordinarios
TRAMOS_A = [
    ("Primera semana (1-7)", 1, 7),
    ("Día 8", 8, 8),
    ("Quincena (15-17)", 15, 17),
    ("Fin de mes (>=28)", 28, 31),
]
# Los tramos del mes del factor vigente, que A reemplaza
TRAMOS_VIGENTES = ("Inicio de mes (1-3)", "Quincena (15-17)", "Fin de mes (>=28)")
FEATURES_B = ["frac_primera_semana", "frac_dias_pago", "frac_prima"]


# ── Marcas de los días de pago ───────────────────────
def es_dia_bancario(marcas: pd.DataFrame) -> pd.Series:
    """Lunes a viernes que no son festivo (dia_semana ISO: 1 = lunes … 7 = domingo)."""
    return (marcas["dia_semana"] <= 5) & ~marcas["es_festivo"].fillna(False).astype(bool)


def dias_de_pago(marcas: pd.DataFrame) -> pd.Series:
    """Marca el día de pago de quincena de cada mes: el 15 y el último día del mes; si no es día bancario, el día
    bancario anterior. `marcas`: dw.dim_tiempo indexada por fecha, con todos los días del calendario."""
    marcas = marcas.sort_index()
    bancario = es_dia_bancario(marcas)
    fechas_bancarias = marcas.index[bancario.to_numpy()]
    pago = pd.Series(False, index=marcas.index)
    fin_de_mes = marcas.index.is_month_end
    for objetivo in marcas.index[(marcas.index.day == 15) | fin_de_mes]:
        previos = fechas_bancarias[fechas_bancarias <= objetivo]
        if len(previos) and (objetivo - previos[-1]).days < 7:
            pago.loc[previos[-1]] = True
    return pago


def marcas_de_pago(marcas: pd.DataFrame) -> pd.DataFrame:
    """Las tres marcas de B sobre dim_tiempo: primera semana del mes, día de pago de quincena y prima."""
    desde, hasta = DIAS_PRIMERA_SEMANA
    dia = marcas.index.day
    return pd.DataFrame({
        "es_primera_semana": (dia >= desde) & (dia <= hasta),
        "es_dia_pago": dias_de_pago(marcas).reindex(marcas.index).fillna(False).astype(bool).to_numpy(),
        "es_prima": marcas["es_periodo_prima"].fillna(False).astype(bool).to_numpy(),
    }, index=marcas.index)


def variables_b(pago: pd.DataFrame, dias_ventana) -> dict:
    """Fracción de los días hábiles de la ventana objetivo con cada marca. La ventana se conoce en el origen (es el
    calendario), así que no hay fuga temporal."""
    m = pago.reindex(pd.DatetimeIndex(dias_ventana)).fillna(False).astype(bool)
    return {"frac_primera_semana": float(m["es_primera_semana"].mean()),
            "frac_dias_pago": float(m["es_dia_pago"].mean()),
            "frac_prima": float(m["es_prima"].mean())}


# ── Tramos del candidato A ───────────────────────────
def banderas_regresion(fechas: pd.DatetimeIndex, marcas: pd.DataFrame) -> pd.DataFrame:
    """Las banderas de la regresión conjunta del notebook 03 para los días hábiles `fechas`, con los tramos del mes
    de A en lugar de los de siempre. La víspera y la resaca de festivo se derivan de los festivos del calendario."""
    marcas = marcas.sort_index()
    festivos = np.array(sorted(marcas.index[marcas["es_festivo"].fillna(False).astype(bool)]), dtype="datetime64[ns]")
    cal = marcas.reindex(fechas)
    f = fechas.to_numpy(dtype="datetime64[ns]")
    if len(festivos):
        j = np.searchsorted(festivos, f, side="left")
        al_proximo = np.where(j < len(festivos), (festivos[np.minimum(j, len(festivos) - 1)] - f) / np.timedelta64(1, "D"), np.nan)
        desde_ultimo = np.where(j > 0, (f - festivos[np.maximum(j - 1, 0)]) / np.timedelta64(1, "D"), np.nan)
    else:
        al_proximo = desde_ultimo = np.full(len(f), np.nan)
    dia, mes = fechas.day, fechas.month
    ordinario = np.isin(mes, MESES_ORDINARIOS)
    df = pd.DataFrame({
        "dia_semana": (fechas.day_of_week + 1).astype(str),
        "es_festivo": cal["es_festivo"].fillna(False).astype(int).to_numpy(),
        "es_vispera": (al_proximo == 1).astype(int),
        "es_resaca": (desde_ultimo == 1).astype(int),
        "es_puente": cal["es_puente_festivo"].fillna(False).astype(int).to_numpy(),
        "es_semana_santa": cal["es_semana_santa"].fillna(False).astype(int).to_numpy(),
        "es_prima": cal["es_periodo_prima"].fillna(False).astype(int).to_numpy(),
        "bloque_diciembre": cal["bloque_diciembre"].fillna("ninguno").to_numpy(),
    }, index=fechas)
    for nombre, desde, hasta in TRAMOS_A:
        df[nombre] = (((dia >= desde) & (dia <= hasta)) & ordinario).astype(int)
    return df


def mco(y: np.ndarray, X: np.ndarray):
    """Mínimos cuadrados ordinarios con errores estándar clásicos (como statsmodels.OLS) y los grados de libertad
    del residuo."""
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    residuo = y - X @ beta
    gl = len(y) - np.linalg.matrix_rank(X)
    sigma2 = float(residuo @ residuo) / gl
    ee = np.sqrt(np.diag(sigma2 * np.linalg.pinv(X.T @ X)))
    return beta, ee, gl


def estimar_tramos(venta: pd.Series, marcas: pd.DataFrame) -> pd.DataFrame:
    """Regresión conjunta del notebook 03 sobre la venta diaria del negocio (índice = días hábiles): log(venta) ~
    día de la semana + tendencia lineal y cuadrática + todas las banderas. Devuelve, por tramo de A, el factor
    (exp del coeficiente), su IC95, los días y si entra (el IC no cruza 1,0)."""
    venta = venta.sort_index()
    fechas = pd.DatetimeIndex(venta.index)
    b = banderas_regresion(fechas, marcas)
    t = np.arange(len(fechas), dtype=float)
    columnas = {"intercepto": np.ones(len(fechas)), "t": t, "t2": t ** 2}
    for d in sorted(b["dia_semana"].unique())[1:]:
        columnas[f"dia_semana_{d}"] = (b["dia_semana"] == d).astype(float).to_numpy()
    for c in ["es_festivo", "es_vispera", "es_resaca", "es_puente", "es_semana_santa", "es_prima"]:
        columnas[c] = b[c].astype(float).to_numpy()
    for nivel in sorted(set(b["bloque_diciembre"]) - {"ninguno"}):
        columnas[f"dic_{nivel}"] = (b["bloque_diciembre"] == nivel).astype(float).to_numpy()
    for nombre, _, _ in TRAMOS_A:
        columnas[nombre] = b[nombre].astype(float).to_numpy()
    nombres = list(columnas)
    X = np.column_stack([columnas[n] for n in nombres])
    # las columnas sin variación (una bandera que no aparece en el periodo) se quitan para no indeterminar la regresión
    activas = [i for i, n in enumerate(nombres) if n == "intercepto" or X[:, i].std() > 0]
    nombres, X = [nombres[i] for i in activas], X[:, activas]
    beta, ee, gl = mco(np.log(np.clip(venta.to_numpy(dtype=float), 1, None)), X)
    critico = float(stats.t.ppf(0.975, gl))
    filas = []
    for nombre, desde, hasta in TRAMOS_A:
        if nombre not in nombres:
            filas.append(dict(tramo=nombre, dia_desde=desde, dia_hasta=hasta, factor=np.nan, ic_bajo=np.nan,
                              ic_alto=np.nan, n_dias=0, incluido=False))
            continue
        i = nombres.index(nombre)
        filas.append(dict(tramo=nombre, dia_desde=desde, dia_hasta=hasta, factor=float(np.exp(beta[i])),
                          ic_bajo=float(np.exp(beta[i] - critico * ee[i])), ic_alto=float(np.exp(beta[i] + critico * ee[i])),
                          n_dias=int(b[nombre].sum()), incluido=False))
    tabla = pd.DataFrame(filas)
    tabla["incluido"] = (tabla["ic_bajo"] > 1) | (tabla["ic_alto"] < 1)
    return tabla


def eventos_a(eventos_vigentes: list[dict], tramos: pd.DataFrame) -> list[dict]:
    """Los eventos de calendario de A: los vigentes sin sus tramos del mes, más los tramos reestimados incluidos,
    cada uno con su rango de días y solo en meses ordinarios (como se estimó)."""
    eventos = [e for e in eventos_vigentes if e["evento"] not in TRAMOS_VIGENTES]
    for t in tramos[tramos["incluido"]].to_dict("records"):
        eventos.append({"evento": t["tramo"], "factor": round(float(t["factor"]), 3), "columna": "dia",
                        "operador": "entre", "valor": [int(t["dia_desde"]), int(t["dia_hasta"])],
                        "meses": MESES_ORDINARIOS})
    return eventos


# ── Regla de selección ───────────────────────────────
def regla_seleccion(comparaciones):
    """Elige entre A y B según el preregistro. `comparaciones`: una fila por candidato con id, costo, costo_ic_bajo
    (mejora de costo frente a P0), wape_ic_alto (mejora de WAPE frente a P0), cobertura y mejora_costo_F3 (mejora
    puntual del costo frente a P0 en el último periodo). Gana el de menor costo entre los que cumplen las cuatro
    condiciones; si ninguno, P0 (no se adopta nada)."""
    t = pd.DataFrame(comparaciones).copy()
    t["cumple_costo"] = t["costo_ic_bajo"] > 0
    t["cumple_wape"] = t["wape_ic_alto"] >= 0
    t["cumple_cobertura"] = (t["cobertura"] - ALPHA).abs() <= TOLERANCIA_COBERTURA
    t["cumple_ultimo_periodo"] = t["mejora_costo_F3"] >= 0
    t["elegible"] = t["cumple_costo"] & t["cumple_wape"] & t["cumple_cobertura"] & t["cumple_ultimo_periodo"]
    elegibles = t[t["elegible"]]
    elegido = "P0" if elegibles.empty else str(elegibles.sort_values("costo").iloc[0]["id"])
    return elegido, t
