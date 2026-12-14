#!/usr/bin/env python3
"""
INV-81 — Evaluación preregistrada de la temporada en la rama intermitente (docs/INV-81-requerimientos.md).
Sigue `preregistro_temporada_2026.json` (en git y en MLflow, run `preregistro_temporada_v1`, antes de calcular la lista de
estacionales o entrenar ningún candidato). Identificadores del JSON, el código y MLflow:
    candidatos  P0 receta vigente reentrenada; V más la venta del año anterior como variable; F P0 con el piso
                estacional; VF V con el piso.
    temporadas  2024 (búsqueda) y 2025 (confirmación), con los orígenes del 1-nov al 15-ene.
    criterios   E1 costo de los estacionales con IC95 por encima de 0; E2 el resto no empeora; E3 cobertura a ±0,05.
Etapas, en orden (la bodega y la matriz de la exploración son las de INV-75, `20_dias_de_pago.py bodega` y
`17_exploracion_2026.py matriz`):
    preregistro      sube el JSON a MLflow (exige que esté en git sin cambios).
    estacionales     la lista de cada temporada (2024, 2025 y 2026) con las ventas anteriores a su inicio, y su peso.
    matriz           la rama intermitente de la matriz con la venta del año anterior corregida, su versión relativa, el
                     crecimiento del negocio por origen y las marcas de estacional por temporada.
    busqueda         P0, V, F y VF en la temporada 2024, el factor del piso, la regla de selección y su registro.
    confirmacion     una sola vez: el elegido y P0 en la temporada 2025.
    confirmacion_piso  desviación 1: F (el piso sobre P0) en la temporada 2025, una sola vez.
    desfase          el escenario de hoy: variables al último origen antes de octubre y la ventana en cada origen de la
                     temporada (se reporta).
    ejemplo          los productos de --productos en --sucursal con los datos al último día y la ventana desde --hoy.
    ajuste_estratos  tarea 7: el ajuste por estrato del paquete congelado reestimado con ene-jun 2026, evaluado en jul-sep.
Las filas quedan en `<dw>/temporada/`, fuera de git; a MLflow van solo agregados (y el ejemplo, que es local).
Uso, desde la raíz del repo, con MLflow en el 5000:
    python notebooks/21_temporada.py preregistro | estacionales | matriz | busqueda | confirmacion | desfase
    python notebooks/21_temporada.py ejemplo --productos COD1,COD2 --sucursal PRINCIPAL --hoy 2026-12-13
    python notebooks/21_temporada.py ajuste_estratos
"""
import argparse
import importlib
import json
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(RAIZ / "ml_service"))
import evaluar_nivel1 as ev  # noqa: E402
import exploracion_2026 as ex  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import temporada as tp  # noqa: E402
from modelos_nivel1 import offset_conformal  # noqa: E402

from prediccion.features import Calendario, factor_calendario  # noqa: E402

hold = importlib.import_module("16_holdout_2026")
expl = importlib.import_module("17_exploracion_2026")

RUTA_PREREGISTRO = Path(__file__).resolve().parent / "preregistro_temporada_2026.json"
EXPERIMENTO = "EDA-fix-nivel1-21-temporada-2026"
RUN_PREREGISTRO = "preregistro_temporada_v1"
DW_DEFECTO = RAIZ / "data" / "processed_real" / "evaluacion_inv75"
SEMILLA, B = expl.SEMILLA, expl.B
H = ex.HORIZONTE
ANIOS_LISTA = (2024, 2025, 2026)
COL_V = "venta_aa_rel"


def mlflow_cliente():
    mlflow = expl.mlflow_cliente()
    mlflow.set_experiment(EXPERIMENTO)
    return mlflow


def runs_previos(mlflow, nombre):
    exp = mlflow.get_experiment_by_name(EXPERIMENTO)
    return mlflow.search_runs([exp.experiment_id], filter_string=f"tags.mlflow.runName = '{nombre}'")


def exigir(mlflow, *runs):
    for r in runs:
        assert not runs_previos(mlflow, r).empty, f"falta la etapa {r}"


def preregistro():
    return json.loads(RUTA_PREREGISTRO.read_text())


def a_csv(df, ruta):
    df.to_csv(ruta, index=False)
    return ruta


# ── Etapa: preregistro ───────────────────────────────
def etapa_preregistro(args, salida):
    mlflow = mlflow_cliente()
    assert runs_previos(mlflow, RUN_PREREGISTRO).empty, "el preregistro ya está en MLflow"
    rel = RUTA_PREREGISTRO.relative_to(RAIZ)
    sucio = subprocess.run(["git", "-C", str(RAIZ), "status", "--porcelain", str(rel)], capture_output=True, text=True).stdout
    assert not sucio.strip(), f"{rel} tiene cambios sin commit: el preregistro debe estar en git tal cual"
    commit = subprocess.run(["git", "-C", str(RAIZ), "log", "-1", "--format=%h", "--", str(rel)],
                            capture_output=True, text=True).stdout.strip()
    pre = preregistro()
    with mlflow.start_run(run_name=RUN_PREREGISTRO) as run:
        mlflow.set_tags({"hu": "INV-81", "fase": "21-temporada-2026", "etapa": "preregistro", "commit_preregistro": commit,
                         "fecha_preregistro": pre["fecha_preregistro"],
                         "estado": "antes de la lista de estacionales y de entrenar candidatos"})
        mlflow.log_artifact(str(RUTA_PREREGISTRO))
        print(f"MLflow: run {RUN_PREREGISTRO} = {run.info.run_id} (preregistro en el commit {commit})")


# ── Datos comunes ────────────────────────────────────
def ventas(dw):
    """Ventas netas por línea con su valor (sin devoluciones, cantidad > 0), como dw.v_ventas_diarias_netas."""
    v = pd.read_csv(dw / "fact_ventas.csv", usecols=["codigo_item", "sucursal", "fecha", "cantidad", "valor_total", "es_devolucion"],
                    dtype={"codigo_item": str}, parse_dates=["fecha"])
    return v[(~v["es_devolucion"]) & (v["cantidad"] > 0)].drop(columns="es_devolucion")


def calendario_de(dw, netas):
    habiles = pd.DatetimeIndex(sorted(netas["fecha"].unique()))
    marcas = pd.read_csv(dw / "dim_tiempo.csv", parse_dates=["fecha"]).set_index("fecha")
    return Calendario(habiles=habiles, marcas=marcas)


def serie_ancha(netas, habiles, pares):
    """Unidades por día hábil (filas) y par (columnas), en el orden de `pares`, y su acumulada."""
    clave = netas["codigo_item"] + "|" + netas["sucursal"]
    sub = netas[clave.isin(set(pares))].assign(par=clave)
    x = (sub.pivot_table(index="fecha", columns="par", values="cantidad", aggfunc="sum")
         .reindex(index=habiles, columns=pares).fillna(0.0).to_numpy(dtype=float))
    return x, tp.acumulada(x)


def totales_diarios(netas, habiles):
    return netas.groupby("fecha")["cantidad"].sum().reindex(habiles, fill_value=0.0)


def leer_matriz(salida):
    return pd.read_parquet(salida / "matriz.parquet")


def lista(salida, anio):
    t = pd.read_csv(salida / f"estacionales_{anio}.csv", dtype={"codigo_item": str})
    return set(t.loc[t["estacional"], "codigo_item"])


# ── Etapa: estacionales ──────────────────────────────
def etapa_estacionales(args, salida):
    t0 = time.time()
    mlflow = mlflow_cliente()
    exigir(mlflow, RUN_PREREGISTRO)
    v = ventas(args.dw)
    v["anio"], v["mes"] = v["fecha"].dt.year, v["fecha"].dt.month
    resumen = []
    for anio in ANIOS_LISTA:
        corte = pd.Timestamp(f"{anio}-10-31")
        hasta = v[v["fecha"] <= corte]
        mensual = hasta.groupby(["codigo_item", "anio", "mes"], as_index=False).agg(unidades=("cantidad", "sum"))
        meses = set(zip(hasta["anio"], hasta["mes"]))
        t = tp.estacionales(mensual, meses)
        a_csv(t.reset_index(), salida / f"estacionales_{anio}.csv")
        est = set(t.index[t["estacional"]])
        # peso en los 12 meses anteriores al corte y en el diciembre anterior
        doce = hasta[hasta["fecha"] > corte - pd.DateOffset(years=1)]
        dic = v[(v["anio"] == anio - 1) & (v["mes"] == 12)]
        es = doce["codigo_item"].isin(est)
        fila = dict(temporada=anio, corte=str(corte.date()), estacionales=len(est),
                    navidenos=int(t.loc[t["estacional"], "mes_inicio"].isin([11, 12]).sum()),
                    con_30_unidades=int((t["unidades"] >= tp.MIN_UNIDADES).sum()),
                    peso_unidades=float(doce.loc[es, "cantidad"].sum() / doce["cantidad"].sum()),
                    peso_valor=float(doce.loc[es, "valor_total"].sum() / doce["valor_total"].sum()),
                    peso_diciembre=(float(dic.loc[dic["codigo_item"].isin(est), "cantidad"].sum() / dic["cantidad"].sum())
                                    if len(dic) else np.nan))
        resumen.append(fila)
    resumen = pd.DataFrame(resumen)
    a_csv(resumen, salida / "estacionales_resumen.csv")
    print(resumen.round(4).to_string(index=False))
    with mlflow.start_run(run_name="estacionales") as run:
        mlflow.set_tags({"hu": "INV-81", "etapa": "estacionales", "commit": hold.commit_actual()})
        for f in resumen.to_dict("records"):
            for k in ("estacionales", "navidenos", "peso_unidades", "peso_valor", "peso_diciembre"):
                if pd.notna(f[k]):
                    mlflow.log_metric(f"T{f['temporada']}_{k}", float(f[k]))
        mlflow.log_artifact(str(salida / "estacionales_resumen.csv"))
        print(f"MLflow: run estacionales = {run.info.run_id}; {time.time() - t0:.0f} s")


# ── Etapa: matriz ────────────────────────────────────
def etapa_matriz(args, salida):
    t0 = time.time()
    m = pd.read_parquet(args.dw / "exploracion_2026" / "matriz_exploracion.parquet")
    m = m[m["rama"] == "intermitente"].reset_index(drop=True)
    netas = hold.ventas_netas(args.dw)
    cal = calendario_de(args.dw, netas)
    pares = sorted(m["par"].unique())
    _, acum = serie_ancha(netas, cal.habiles, pares)
    tot = totales_diarios(netas, cal.habiles)
    bloques = []
    for origen in sorted(m["fecha_origen"].unique()):
        dias = cal.proximos_habiles(origen, H)
        bloques.append(pd.DataFrame({"par": pares, "fecha_origen": origen,
                                     "venta_aa_nueva": tp.venta_anio_anterior(acum, cal.habiles, dias[0], dias[-1]),
                                     "crecimiento": tp.crecimiento(tot, origen)}))
    nuevas = pd.concat(bloques, ignore_index=True)
    m = m.merge(nuevas, on=["par", "fecha_origen"], how="left", validate="one_to_one")
    iguales = m["venta_aa_nueva"].notna()
    dif = float(np.nanmax(np.abs(m.loc[iguales, "venta_aa_nueva"] - m.loc[iguales, "venta_aa"])))
    assert dif < 1e-9, f"la venta del año anterior corregida difiere de la de la exploración fuera del hueco: {dif}"
    cambiadas = m["venta_aa_nueva"].isna() & m["venta_aa"].notna()
    print(f"venta del año anterior: igual a la de la exploración donde hay dato (máx |dif| {dif:.1e}); "
          f"{int(cambiadas.sum()):,} filas pasan a sin dato (antes {int((m.loc[cambiadas, 'venta_aa'] == 0).sum()):,} en cero), "
          f"con orígenes de {m.loc[cambiadas, 'fecha_origen'].min().date()} a {m.loc[cambiadas, 'fecha_origen'].max().date()}")
    m = m.rename(columns={"venta_aa": "venta_aa_exploracion"}).rename(columns={"venta_aa_nueva": "venta_aa"})
    m[COL_V] = m["venta_aa"] / expl.base_de(m)
    for anio in ANIOS_LISTA:
        m[f"estacional_{anio}"] = m["codigo_item"].isin(lista(salida, anio))
    m.to_parquet(salida / "matriz.parquet", index=False)
    print(f"matriz intermitente: {len(m):,} filas; crecimiento por origen de {m['crecimiento'].min():.3f} a "
          f"{m['crecimiento'].max():.3f}; {time.time() - t0:.0f} s")


# ── Candidatos y métricas ────────────────────────────
def especificacion(features_base):
    return {"P0": ("lgb", features_base), "V": ("lgb", features_base + [COL_V])}


def con_piso(d, base, factor, marca):
    return tp.aplicar_piso(d[f"p50_{base}"], d[f"pneg_{base}"], d["venta_aa"], d[marca], factor, d["crecimiento"])


def elegir_factor(d, base, marca):
    """El factor del piso con menor costo de los estacionales en `d` (solo en la búsqueda)."""
    est = d[marca].to_numpy()
    costos = {}
    for f in tp.FACTORES_PISO:
        _, pneg = con_piso(d, base, f, marca)
        costos[f] = float(expl.costo(d["y"].to_numpy()[est], pneg[est]).sum())
    return min(costos, key=costos.get), costos


def predecir_candidatos(d_tr, d_te, hparams, features_base, factores, marca, base_v=True):
    specs = especificacion(features_base)
    if not base_v:
        specs.pop("V")
    for cid, spec in specs.items():
        t1 = time.time()
        modelo = expl.entrenar(cid, spec, d_tr, hparams)
        d_te[f"p50_{cid}"], d_te[f"pneg_{cid}"] = expl.predecir(modelo, d_te)
        print(f"  {cid}: {time.time() - t1:.0f} s")
    for cid, base in (("F", "P0"), ("VF", "V")):
        if f"p50_{base}" in d_te and cid in factores:
            d_te[f"p50_{cid}"], d_te[f"pneg_{cid}"] = con_piso(d_te, base, factores[cid], marca)
    return d_te


def comparar(d, cid, marca):
    """Métricas de `cid` frente a P0 en las filas `d`: estacionales, resto y la rama."""
    est = d[marca].to_numpy()
    y = d["y"].to_numpy()
    c = {k: expl.costo(y, d[f"pneg_{k}"].to_numpy()) for k in (cid, "P0")}
    me = ev.mejora_perdida_con_ic(d[est], c[cid][est], c["P0"][est], B, SEMILLA)
    mr = ev.mejora_perdida_con_ic(d[~est], c[cid][~est], c["P0"][~est], B, SEMILLA) if cid not in ("F",) else \
        dict(mejora_rel=0.0, ic_bajo=0.0, ic_alto=0.0)
    w = ev.mejora_con_ic(d[est], "y", f"p50_{cid}", "p50_P0", B, SEMILLA) if cid != "P0" else dict(mejora_rel=np.nan, ic_bajo=np.nan)
    return dict(id=cid, costo_est=float(c[cid][est].sum()), est_mejora=me["mejora_rel"], est_ic_bajo=me["ic_bajo"],
                est_ic_alto=me["ic_alto"], resto_mejora=mr["mejora_rel"], resto_ic_bajo=mr["ic_bajo"], resto_ic_alto=mr["ic_alto"],
                cobertura=float((y <= d[f"pneg_{cid}"].to_numpy()).mean()),
                cobertura_est=float((y[est] <= d[f"pneg_{cid}"].to_numpy()[est]).mean()) if est.any() else np.nan,
                wape_est=ev.wape(y[est], d[f"p50_{cid}"].to_numpy()[est]), wape_est_mejora=w["mejora_rel"],
                n_filas_est=int(est.sum()), n_productos_est=int(d.loc[est, "codigo_item"].nunique()),
                con_venta_aa_est=float(d.loc[est, "venta_aa"].notna().mean()) if est.any() else np.nan)


def por_origen(d, ids, marca):
    est = d[marca]
    g = d[est].assign(**{f"c_{k}": expl.costo(d.loc[est, "y"], d.loc[est, f"pneg_{k}"]) for k in ids})
    t = g.groupby("fecha_origen")[[f"c_{k}" for k in ids]].sum()
    for k in ids:
        if k != "P0":
            t[f"mejora_{k}"] = 1 - t[f"c_{k}"] / t["c_P0"]
    t.index = t.index.strftime("%Y-%m-%d")
    return t


def registrar(nombre, tags, tabla, artefactos, extra_metricas=None):
    mlflow = mlflow_cliente()
    with mlflow.start_run(run_name=nombre) as run:
        mlflow.set_tags({"hu": "INV-81", "etapa": nombre, "commit": hold.commit_actual(), **tags})
        for f in tabla.to_dict("records"):
            pref = f.get("id", "")
            for k, v in f.items():
                if k != "id" and isinstance(v, (int, float, np.floating)) and not isinstance(v, bool) and np.isfinite(v):
                    mlflow.log_metric(f"{pref}_{k}" if pref else k, float(v))
        for k, v in (extra_metricas or {}).items():
            mlflow.log_metric(k, float(v))
        for a in artefactos:
            mlflow.log_artifact(str(a))
        print(f"MLflow: run {nombre} = {run.info.run_id}")


def particion_temporada(m, t):
    tr, te = ex.particion(m["fecha_origen"], m["fin_ventana"], t["origenes_desde"], t["origenes_hasta"])
    d_tr, d_te = m[tr], m[te].copy()
    assert d_te["fecha_origen"].nunique() == t["origenes_esperados"], \
        f"orígenes de la temporada {t['temporada']}: {d_te['fecha_origen'].nunique()} frente a {t['origenes_esperados']}"
    print(f"temporada {t['temporada']}: entrenamiento {len(d_tr):,} filas (ventanas hasta {d_tr['fin_ventana'].max().date()}), "
          f"prueba {len(d_te):,} filas en {d_te['fecha_origen'].nunique()} orígenes")
    return d_tr, d_te


# ── Etapa: búsqueda ──────────────────────────────────
def etapa_busqueda(args, salida):
    t0 = time.time()
    pre = preregistro()
    mlflow = mlflow_cliente()
    exigir(mlflow, RUN_PREREGISTRO, "estacionales")
    previos = runs_previos(mlflow, "busqueda")
    assert previos.empty or args.repetir, "la búsqueda ya está registrada; repetirla exige --repetir con el motivo"
    congelado = expl.cargar_paquetes()["intermitente"]
    t = pre["temporadas"]["busqueda"]
    marca = f"estacional_{t['temporada']}"
    d_tr, d_te = particion_temporada(leer_matriz(salida), t)
    d_te = predecir_candidatos(d_tr, d_te, congelado["hparams"], list(congelado["features"]), {}, marca)
    factores, costos_factor = {}, {}
    for cid, base in (("F", "P0"), ("VF", "V")):
        factores[cid], costos_factor[cid] = elegir_factor(d_te, base, marca)
        d_te[f"p50_{cid}"], d_te[f"pneg_{cid}"] = con_piso(d_te, base, factores[cid], marca)
    d_te.to_parquet(salida / "busqueda_predicciones.parquet", index=False)
    tabla = pd.DataFrame([comparar(d_te, k, marca) for k in ("P0", "V", "F", "VF")])
    elegido, detalle = tp.regla_seleccion(tabla[tabla["id"] != "P0"].to_dict("records"))
    origen = por_origen(d_te, ["P0", "V", "F", "VF"], marca)
    peso_costo = float(tabla.loc[tabla["id"] == "P0", "costo_est"].iloc[0] /
                       expl.costo(d_te["y"], d_te["pneg_P0"]).sum())
    a_csv(tabla, salida / "busqueda_candidatos.csv")
    a_csv(detalle, salida / "busqueda_seleccion.csv")
    origen.to_csv(salida / "busqueda_por_origen.csv")
    seleccion = dict(elegido=elegido, factores=factores, costos_por_factor=costos_factor, peso_costo_estacionales=peso_costo,
                     fecha=pd.Timestamp.now().isoformat(timespec="seconds"), regla=pre["regla_seleccion"],
                     candidatos=tabla.to_dict("records"))
    (salida / "seleccion.json").write_text(json.dumps(hold.a_json(seleccion), ensure_ascii=False, indent=2))
    pd.set_option("display.width", 250)
    cols = ["id", "est_mejora", "est_ic_bajo", "est_ic_alto", "resto_mejora", "resto_ic_bajo", "resto_ic_alto", "cobertura",
            "cobertura_est", "wape_est", "n_filas_est", "n_productos_est", "con_venta_aa_est"]
    print(tabla[cols].round(4).to_string(index=False))
    print(f"factores del piso: {factores} (costos {costos_factor})")
    print(f"peso de los estacionales en el costo de P0: {peso_costo:.2%}")
    print(origen[[c for c in origen if c.startswith("mejora_")]].round(4).to_string())
    print(f"\nELEGIDO: {elegido}")
    registrar("busqueda", {"elegido": elegido, "intento": str(len(previos) + 1), "confirmacion_tocada": "no",
                           "factores": json.dumps(factores), **({"motivo_repeticion": args.repetir} if args.repetir else {})},
              tabla, [salida / a for a in ("seleccion.json", "busqueda_candidatos.csv", "busqueda_seleccion.csv",
                                           "busqueda_por_origen.csv")], {"peso_costo_estacionales": peso_costo})
    print(f"listo en {time.time() - t0:.0f} s")


# ── Etapa: confirmación ──────────────────────────────
def etapa_confirmacion(args, salida, candidato=None, nombre="confirmacion"):
    t0 = time.time()
    pre = preregistro()
    mlflow = mlflow_cliente()
    exigir(mlflow, "busqueda")
    sel = json.loads((salida / "seleccion.json").read_text())
    assert sel["elegido"] != "P0", "la búsqueda no eligió ningún candidato: el protocolo no corre la confirmación"
    previos = runs_previos(mlflow, nombre)
    assert previos.empty or args.repetir, f"{nombre} se corre una sola vez; repetirla exige --repetir con el motivo"
    congelado = expl.cargar_paquetes()["intermitente"]
    t = pre["temporadas"]["confirmacion"]
    marca = f"estacional_{t['temporada']}"
    elegido = candidato or sel["elegido"]
    d_tr, d_te = particion_temporada(leer_matriz(salida), t)
    d_te = predecir_candidatos(d_tr, d_te, congelado["hparams"], list(congelado["features"]),
                               {k: v for k, v in sel["factores"].items() if k == elegido}, marca, base_v=elegido in ("V", "VF"))
    d_te.to_parquet(salida / f"{nombre}_predicciones.parquet", index=False)
    fila = comparar(d_te, elegido, marca)
    reglas, entra = tp.reglas_confirmacion(fila["est_ic_bajo"], fila["resto_ic_alto"], fila["cobertura"])
    tabla = pd.DataFrame([comparar(d_te, "P0", marca), fila])
    origen = por_origen(d_te, ["P0", elegido], marca)
    a_csv(tabla, salida / f"{nombre}.csv")
    origen.to_csv(salida / f"{nombre}_por_origen.csv")
    resultado = dict(elegido=elegido, factor=sel["factores"].get(elegido), reglas=reglas, entra=entra,
                     fecha=pd.Timestamp.now().isoformat(timespec="seconds"), metricas=fila)
    (salida / f"{nombre}.json").write_text(json.dumps(hold.a_json(resultado), ensure_ascii=False, indent=2))
    print(tabla.round(4).to_string(index=False))
    print(origen.round(4).to_string())
    print(f"\nREGLAS: {reglas} → {'ENTRA' if entra else 'NO ENTRA'}")
    registrar(nombre, {"elegido": elegido, "entra": str(entra), "intento": str(len(previos) + 1),
                               **{k: str(v) for k, v in reglas.items()},
                               **({"motivo_repeticion": args.repetir} if args.repetir else {})},
              tabla, [salida / f"{nombre}.json", salida / f"{nombre}.csv", salida / f"{nombre}_por_origen.csv"])
    print(f"listo en {time.time() - t0:.0f} s")


def etapa_confirmacion_piso(args, salida):
    """Desviación 1 del preregistro: F en la temporada 2025, con las mismas reglas."""
    assert any(d["id"] == 1 for d in preregistro().get("desviaciones", [])), "la desviación 1 no está en el preregistro"
    exigir(mlflow_cliente(), "confirmacion")
    etapa_confirmacion(args, salida, candidato="F", nombre="confirmacion_piso")


# ── Etapa: escenario con desfase ─────────────────────
def filas_con_desfase(base, origen_t, cal, habiles, acum, col, parametros):
    """Las filas del último origen antes de octubre con la ventana objetivo después de `origen_t`: el objetivo, el factor
    de calendario y la venta del año anterior de esa ventana; las demás variables, las del último dato."""
    d = base.copy()
    i = habiles.get_loc(origen_t)
    j = d["par"].map(col).to_numpy()
    dias = cal.proximos_habiles(origen_t, H)
    d["y"] = acum[i + H + 1, j] - acum[i + 1, j]
    d["factor_calendario_ventana"] = factor_calendario(cal, origen_t, parametros)
    d["venta_aa"] = tp.venta_anio_anterior(acum, habiles, dias[0], dias[-1])[j]
    d[COL_V] = d["venta_aa"] / expl.base_de(d)
    d["desfase_habiles"] = i - habiles.get_loc(d["fecha_origen"].iloc[0])
    d["fecha_objetivo"] = origen_t
    return d


def etapa_desfase(args, salida):
    t0 = time.time()
    pre = preregistro()
    mlflow = mlflow_cliente()
    exigir(mlflow, "busqueda")
    sel = json.loads((salida / "seleccion.json").read_text())
    congelado = expl.cargar_paquetes()["intermitente"]
    parametros = json.loads(hold.RUTA_PARAMETROS.read_text())
    m = leer_matriz(salida)
    netas = hold.ventas_netas(args.dw)
    cal = calendario_de(args.dw, netas)
    pares = sorted(m["par"].unique())
    _, acum = serie_ancha(netas, cal.habiles, pares)
    col = {p: j for j, p in enumerate(pares)}
    tablas = []
    for clave in ("busqueda", "confirmacion"):
        t = pre["temporadas"][clave]
        marca = f"estacional_{t['temporada']}"
        origenes = sorted(m["fecha_origen"].unique())
        ultimo = max(o for o in origenes if o <= pd.Timestamp(f"{t['temporada']}-09-30"))
        objetivos = [o for o in origenes if pd.Timestamp(t["origenes_desde"]) <= o <= pd.Timestamp(t["origenes_hasta"])]
        d_tr = m[(m["fin_ventana"] <= ultimo) & (m["fecha_origen"] < ultimo)]
        base = m[m["fecha_origen"] == ultimo]
        d = pd.concat([filas_con_desfase(base, o, cal, cal.habiles, acum, col, parametros) for o in objetivos], ignore_index=True)
        print(f"temporada {t['temporada']}: datos al {pd.Timestamp(ultimo).date()}, {len(objetivos)} ventanas "
              f"(desfase de {d['desfase_habiles'].min()} a {d['desfase_habiles'].max()} días hábiles), {len(d):,} filas")
        d = predecir_candidatos(d_tr, d, congelado["hparams"], list(congelado["features"]), sel["factores"], marca)
        d.to_parquet(salida / f"desfase_{t['temporada']}.parquet", index=False)
        tabla = pd.DataFrame([comparar(d, k, marca) for k in ("P0", "V", "F", "VF")]).assign(temporada=t["temporada"])
        tablas.append(tabla)
        print(tabla[["id", "est_mejora", "est_ic_bajo", "est_ic_alto", "resto_mejora", "resto_ic_alto", "cobertura",
                     "cobertura_est", "n_productos_est"]].round(4).to_string(index=False))
    tabla = pd.concat(tablas, ignore_index=True)
    a_csv(tabla, salida / "desfase.csv")
    tabla_ml = tabla.assign(id=tabla["id"] + "_T" + tabla["temporada"].astype(str)).drop(columns="temporada")
    registrar("desfase", {"decide": "no"}, tabla_ml, [salida / "desfase.csv"])
    print(f"listo en {time.time() - t0:.0f} s")


# ── Etapa: ejemplo de diciembre ──────────────────────
def etapa_ejemplo(args, salida):
    assert args.productos, "--productos es obligatorio (códigos separados por coma)"
    t0 = time.time()
    mlflow = mlflow_cliente()
    exigir(mlflow, "busqueda")
    sel = json.loads((salida / "seleccion.json").read_text())
    congelado = expl.cargar_paquetes()["intermitente"]
    parametros = json.loads(hold.RUTA_PARAMETROS.read_text())
    # el caso real es la bodega de operación (la que sirve el pronóstico): la serie de INV-63 de la bodega de evaluación
    # no tiene algunos productos de temporada
    dw = args.dw_ejemplo.resolve()
    netas = hold.ventas_netas(dw)
    cal = calendario_de(dw, netas)
    ultimo = cal.ultima_fecha
    hoy = pd.Timestamp(args.hoy)
    codigos = [c.strip() for c in args.productos.split(",") if c.strip()]
    pares = [f"{c}|{args.sucursal}" for c in codigos]
    sub = netas[netas["codigo_item"].isin(codigos) & (netas["sucursal"] == args.sucursal)]
    series = {k: pd.Series(g["cantidad"].to_numpy(), index=pd.DatetimeIndex(g["fecha"]))
              for k, g in sub.groupby(["codigo_item", "sucursal"], sort=True)}
    productos = pd.read_csv(dw / "dim_producto.csv", dtype={"codigo_item": str}).set_index("codigo_item")
    atributos = productos[list(parametros["condiciones_producto"].values())].to_dict("index")
    filas, saltos = hold.construir_filas(series, atributos, cal, [ultimo], parametros)
    assert len(filas), f"ningún producto tiene historia suficiente al {ultimo.date()}: {saltos}"
    filas["par"] = filas["codigo_item"] + "|" + filas["sucursal"]
    _, acum = serie_ancha(netas, cal.habiles, pares)
    j = filas["par"].map({p: k for k, p in enumerate(pares)}).to_numpy()
    dias = cal.proximos_habiles(hoy, H)
    filas["factor_calendario_ventana"] = factor_calendario(cal, hoy, parametros)
    filas["venta_aa"] = tp.venta_anio_anterior(acum, cal.habiles, dias[0], dias[-1])[j]
    filas[COL_V] = filas["venta_aa"] / expl.base_de(filas)
    filas["crecimiento"] = tp.crecimiento(totales_diarios(netas, cal.habiles), ultimo)
    v = ventas(dw)
    v = v[v["fecha"] <= pd.Timestamp("2026-10-31")]
    mensual = (v.assign(anio=v["fecha"].dt.year, mes=v["fecha"].dt.month)
               .groupby(["codigo_item", "anio", "mes"], as_index=False).agg(unidades=("cantidad", "sum")))
    est_2026 = tp.estacionales(mensual, set(zip(v["fecha"].dt.year, v["fecha"].dt.month)))
    filas["estacional_2026"] = filas["codigo_item"].map(est_2026["estacional"]).fillna(False).astype(bool)
    filas["p50_congelado"], filas["pneg_congelado"] = hold.predecir_lote(congelado, filas)
    elegido = sel["elegido"]
    if elegido in ("V", "VF"):
        # el modelo con la variable, entrenado con todas las ventanas de la matriz de evaluación hasta el último dato
        m = leer_matriz(salida)
        modelo = expl.entrenar("V", especificacion(list(congelado["features"]))["V"],
                               m[m["fin_ventana"] <= ultimo], congelado["hparams"])
        filas["estrato"] = [congelado["estrato_por_par"].get((c, s)) for c, s in zip(filas["codigo_item"], filas["sucursal"])]
        filas["p50_V"], filas["pneg_V"] = expl.predecir(modelo, filas)
    base = "V" if elegido in ("V", "VF") else "congelado"
    if elegido in ("F", "VF"):
        filas["p50_elegido"], filas["pneg_elegido"] = tp.aplicar_piso(
            filas[f"p50_{base}"], filas[f"pneg_{base}"], filas["venta_aa"], filas["estacional_2026"],
            sel["factores"][elegido], filas["crecimiento"])
    elif elegido == "V":
        filas["p50_elegido"], filas["pneg_elegido"] = filas["p50_V"], filas["pneg_V"]
    vista = filas[["codigo_item", "sucursal", "estacional_2026", "venta_aa", "crecimiento", "p50_congelado", "pneg_congelado",
                   *[c for c in ("p50_V", "pneg_V", "p50_elegido", "pneg_elegido") if c in filas]]]
    vista = vista.assign(datos_al=str(ultimo.date()), ventana=f"{dias[0].date()} a {dias[-1].date()}", elegido=elegido)
    a_csv(vista, salida / "ejemplo_diciembre.csv")
    pd.set_option("display.width", 250)
    print(vista.round(1).to_string(index=False))
    print(f"sin historia suficiente al {ultimo.date()}: {saltos}")
    registrar("ejemplo", {"elegido": elegido, "hoy": str(hoy.date()), "datos_al": str(ultimo.date()), "dw": dw.name,
                          **({"motivo_repeticion": args.repetir} if args.repetir else {})},
              pd.DataFrame(), [salida / "ejemplo_diciembre.csv"])
    print(f"listo en {time.time() - t0:.0f} s")


# ── Etapa: ajuste por estrato (tarea 7) ──────────────
def etapa_ajuste_estratos(args, salida):
    t0 = time.time()
    pre = preregistro()["tarea_7"]
    mlflow = mlflow_cliente()
    exigir(mlflow, RUN_PREREGISTRO)
    assert runs_previos(mlflow, "ajuste_estratos").empty or args.repetir, "el ajuste ya está registrado; use --repetir"
    paq = expl.cargar_paquetes()["intermitente"]
    m = leer_matriz(salida)
    m = m[m["fecha_origen"] >= "2026-01-01"].reset_index(drop=True)
    eva = (m["fecha_origen"] >= "2026-07-01") & (m["fecha_origen"] <= "2026-09-30")
    primero = m.loc[eva, "fecha_origen"].min()
    est = (m["fecha_origen"] <= "2026-06-30") & (m["fin_ventana"] <= primero)
    base = m["nivel_medio_60d"].to_numpy() * paq["horizonte"] + paq.get("base_offset", 1.0)
    q = np.asarray(paq["modelo_qneg"].predict(m[paq["features"]]), dtype=float)
    residuo = m["y"].to_numpy() / base - q
    epp = paq["estrato_por_par"]
    estrato = np.array([epp.get((c, s), "sin_estrato") for c, s in zip(m["codigo_item"], m["sucursal"])])
    alpha = paq["alpha_negocio"]
    glob = offset_conformal(residuo[est.to_numpy()], alpha)
    nuevo, n_est = {}, {}
    for e in expl.ESTRATOS:
        k = est.to_numpy() & (estrato == e)
        n_est[e] = int(k.sum())
        nuevo[e] = offset_conformal(residuo[k], alpha) if k.sum() >= tp.MINIMO_FILAS_ESTRATO else glob
    paq_nuevo = {**paq, "offset_relativo_por_estrato": nuevo, "offset_relativo_global": glob}
    d = m[eva]
    _, pneg_actual = hold.predecir_lote(paq, d)
    _, pneg_nuevo = hold.predecir_lote(paq_nuevo, d)
    y = d["y"].to_numpy()
    est_eva = estrato[eva.to_numpy()]
    filas, cob_nueva, n_eva = [], {}, {}
    for e in (*expl.ESTRATOS, "rama"):
        k = np.ones(len(d), bool) if e == "rama" else est_eva == e
        filas.append(dict(estrato=e, n_filas=int(k.sum()), cobertura_actual=float((y[k] <= pneg_actual[k]).mean()),
                          cobertura_nueva=float((y[k] <= pneg_nuevo[k]).mean()),
                          ajuste_actual=paq["offset_relativo_por_estrato"].get(e, paq["offset_relativo_global"]) if e != "rama" else np.nan,
                          ajuste_nuevo=nuevo.get(e, np.nan), filas_estimacion=n_est.get(e, int(est.sum()))))
        if e != "rama":
            cob_nueva[e], n_eva[e] = filas[-1]["cobertura_nueva"], filas[-1]["n_filas"]
    tabla = pd.DataFrame(filas)
    c = ev.mejora_perdida_con_ic(d, expl.costo(y, pneg_nuevo), expl.costo(y, pneg_actual), B, SEMILLA)
    reglas, entra = tp.regla_ajuste_estratos(cob_nueva, n_eva, c["ic_alto"])
    resultado = dict(entra=entra, reglas=reglas, costo_mejora=c, ajuste_nuevo=nuevo, ajuste_global_nuevo=glob,
                     ajuste_actual=paq["offset_relativo_por_estrato"], ajuste_global_actual=paq["offset_relativo_global"],
                     estimacion=pre["estimacion"], evaluacion=pre["evaluacion"], tabla=tabla.to_dict("records"))
    (salida / "ajuste_estratos.json").write_text(json.dumps(hold.a_json(resultado), ensure_ascii=False, indent=2))
    a_csv(tabla, salida / "ajuste_estratos.csv")
    print(tabla.round(4).to_string(index=False))
    print(f"costo de la rama: mejora {c['mejora_rel']:+.4f} [{c['ic_bajo']:+.4f}; {c['ic_alto']:+.4f}]")
    print(f"\nREGLAS: {reglas} → {'ENTRA' if entra else 'NO ENTRA'}")
    registrar("ajuste_estratos", {"entra": str(entra), **{k: str(v) for k, v in reglas.items()}},
              tabla.rename(columns={"estrato": "id"}), [salida / "ajuste_estratos.json", salida / "ajuste_estratos.csv"],
              {"costo_mejora": c["mejora_rel"], "costo_ic_bajo": c["ic_bajo"], "costo_ic_alto": c["ic_alto"]})
    print(f"listo en {time.time() - t0:.0f} s")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("etapa", choices=["preregistro", "estacionales", "matriz", "busqueda", "confirmacion", "confirmacion_piso", "desfase",
                                      "ejemplo", "ajuste_estratos"])
    ap.add_argument("--dw", type=Path, default=DW_DEFECTO)
    ap.add_argument("--repetir", help="motivo para repetir una etapa ya registrada (queda en MLflow)")
    ap.add_argument("--productos", help="ejemplo: códigos de producto separados por coma")
    ap.add_argument("--sucursal", default="PRINCIPAL")
    ap.add_argument("--hoy", default="2026-12-13")
    ap.add_argument("--dw-ejemplo", type=Path, default=RAIZ / "data" / "processed_real" / "operacion_2026-09-30",
                    help="ejemplo: la bodega de operación, la que sirve el pronóstico")
    args = ap.parse_args()
    args.dw = args.dw.resolve()
    salida = args.dw / "temporada"
    salida.mkdir(parents=True, exist_ok=True)
    globals()[f"etapa_{args.etapa}"](args, salida)


if __name__ == "__main__":
    main()
