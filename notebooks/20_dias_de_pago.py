#!/usr/bin/env python3
"""
INV-75 — Evaluación preregistrada de los días de pago en la rama intermitente (docs/INV-75-requerimientos.md).
Sigue `preregistro_dias_de_pago_2026.json` (en git desde el 13-dic y en MLflow, run `preregistro_dias_de_pago_v1`,
antes de estimar los tramos o entrenar ningún candidato). Identificadores del JSON, el código y MLflow:
    candidatos  P0 receta vigente reentrenada; A tramos del mes corregidos en el factor de calendario; B variables de
                días de pago (primera semana del mes, día de pago de quincena y prima).
    periodos    F1, F2 y F3, los de la exploración de INV-63 (jul-dic 2025, ene-feb 2026 y mar a 3-may 2026).
    criterios   E1 costo frente a P0 con IC95 por encima de 0; E2 WAPE no peor; E3 cobertura a ±0,05 de 0,893.
Etapas, en orden:
    bodega        arma la bodega de evaluación: la serie 2022-2025 de `data/processed_real` (la de INV-63, huella
                  82d3a820b3d9) y las ventas 2026 de `data/processed_real/operacion_2026-09-30` (desviación 1 del JSON).
    (fuera)       las filas del holdout y la matriz de la exploración, con el código de INV-63 sobre esa bodega:
                    python notebooks/16_holdout_2026.py --dw D --inventario-dic … --inventario-sep … --sin-mlflow
                    python notebooks/17_exploracion_2026.py matriz --dw D --inventario-dic … --inventario-sep …
    preregistro   sube el JSON a MLflow (exige que esté en git sin cambios).
    tramos        estima los tramos del mes de A con los días hábiles de 2022 a 2024 y los registra.
    variables     agrega a la matriz el factor de A y las variables de B (por origen: dependen solo del calendario).
    busqueda      los tres candidatos en F1 a F3, la regla de selección y su registro.
    confirmacion  una sola vez: el elegido y P0, entrenados con las ventanas hasta el 18-may-2026, en los 9 orígenes.
Las filas quedan en `<dw>/dias_de_pago/`, fuera de git; a MLflow van solo agregados.
Uso, desde la raíz del repo, con MLflow en el 5000:
    python notebooks/20_dias_de_pago.py bodega
    python notebooks/20_dias_de_pago.py preregistro | tramos | variables | busqueda | confirmacion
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
import dias_de_pago as dp  # noqa: E402
import evaluar_nivel1 as ev  # noqa: E402
import exploracion_2026 as ex  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from prediccion.features import Calendario, factor_calendario  # noqa: E402

hold = importlib.import_module("16_holdout_2026")
expl = importlib.import_module("17_exploracion_2026")

RUTA_PREREGISTRO = Path(__file__).resolve().parent / "preregistro_dias_de_pago_2026.json"
EXPERIMENTO = "EDA-fix-nivel1-20-dias-de-pago-2026"
DW_DEFECTO = RAIZ / "data" / "processed_real" / "evaluacion_inv75"
SERIE_BASE = RAIZ / "data" / "processed_real"
OPERACION = RAIZ / "data" / "processed_real" / "operacion_2026-09-30"
TRAMOS_DESDE, TRAMOS_HASTA = "2022-01-01", "2024-12-31"
SEMILLA, B = expl.SEMILLA, expl.B
COL_FACTOR_A = "factor_calendario_ventana_A"


def mlflow_cliente():
    mlflow = expl.mlflow_cliente()          # el MLflow local (MLFLOW_TRACKING_URI o el 5000)
    mlflow.set_experiment(EXPERIMENTO)
    return mlflow


def runs_previos(mlflow, nombre):
    exp = mlflow.get_experiment_by_name(EXPERIMENTO)
    return mlflow.search_runs([exp.experiment_id], filter_string=f"tags.mlflow.runName = '{nombre}'")


def exigir_preregistro(mlflow):
    assert not runs_previos(mlflow, "preregistro_dias_de_pago_v1").empty, "falta la etapa preregistro"


# ── Etapa: bodega de evaluación ──────────────────────
def etapa_bodega(dw):
    """La serie 2022-2025 de INV-63 y las ventas 2026 de la operación; los productos de INV-63 con sus atributos y los
    nuevos de 2026; el calendario, las sucursales y el inventario de la operación."""
    t0 = time.time()
    dw.mkdir(parents=True, exist_ok=True)
    base = pd.read_csv(SERIE_BASE / "fact_ventas.csv", dtype={"codigo_item": str}, encoding="utf-8-sig")
    oper = pd.read_csv(OPERACION / "fact_ventas.csv", dtype={"codigo_item": str}, encoding="utf-8-sig")
    assert base["fecha"].max() <= "2025-12-31", "la serie base no debe traer 2026"
    nuevas = oper.loc[oper["fecha"] >= "2026-01-01", base.columns]
    ventas = pd.concat([base, nuevas], ignore_index=True)
    ventas.to_csv(dw / "fact_ventas.csv", index=False)
    pb = pd.read_csv(SERIE_BASE / "dim_producto.csv", dtype={"codigo_item": str}, encoding="utf-8-sig")
    po = pd.read_csv(OPERACION / "dim_producto.csv", dtype={"codigo_item": str}, encoding="utf-8-sig")
    productos = pd.concat([pb, po.loc[~po["codigo_item"].isin(pb["codigo_item"]), pb.columns]], ignore_index=True)
    productos.to_csv(dw / "dim_producto.csv", index=False)
    for nombre in ("dim_tiempo.csv", "dim_sucursal.csv", "fact_inventario.csv"):
        (dw / nombre).write_bytes((OPERACION / nombre).read_bytes())
    netas = hold.ventas_netas(dw)
    hold.compuerta_serie(netas)
    print(f"bodega de evaluación en {dw}: {len(base):,} ventas 2022-2025 + {len(nuevas):,} de 2026 "
          f"(hasta {nuevas['fecha'].max()}); {len(productos):,} productos ({len(productos) - len(pb)} nuevos de 2026); "
          f"{time.time() - t0:.0f} s")


# ── Etapa: preregistro ───────────────────────────────
def etapa_preregistro(args):
    mlflow = mlflow_cliente()
    assert runs_previos(mlflow, "preregistro_dias_de_pago_v1").empty, "el preregistro ya está en MLflow"
    rel = RUTA_PREREGISTRO.relative_to(RAIZ)
    sucio = subprocess.run(["git", "-C", str(RAIZ), "status", "--porcelain", str(rel)], capture_output=True, text=True).stdout
    assert not sucio.strip(), f"{rel} tiene cambios sin commit: el preregistro debe estar en git tal cual"
    commit = subprocess.run(["git", "-C", str(RAIZ), "log", "-1", "--format=%h", "--", str(rel)],
                            capture_output=True, text=True).stdout.strip()
    pre = json.loads(RUTA_PREREGISTRO.read_text())
    with mlflow.start_run(run_name="preregistro_dias_de_pago_v1") as run:
        mlflow.set_tags({"hu": "INV-75", "fase": "20-dias-de-pago-2026", "etapa": "preregistro",
                         "commit_preregistro": commit, "fecha_preregistro": pre["fecha_preregistro"],
                         "estado": "antes de estimar tramos y de entrenar candidatos"})
        mlflow.log_artifact(str(RUTA_PREREGISTRO))
        print(f"MLflow: run preregistro_dias_de_pago_v1 = {run.info.run_id} (preregistro en el commit {commit})")


# ── Etapa: tramos del candidato A ────────────────────
def venta_negocio(dw):
    """La venta diaria del negocio en valor, como el notebook 03: sin devoluciones, cantidad > 0, sin SIN_SUCURSAL ni
    BODEGA_CENTRAL, en los días hábiles (días con venta neta)."""
    v = pd.read_csv(dw / "fact_ventas.csv", usecols=["sucursal", "fecha", "cantidad", "valor_total", "es_devolucion"],
                    parse_dates=["fecha"])
    v = v[~v["es_devolucion"].astype(bool) & (v["cantidad"] > 0) & ~v["sucursal"].isin(["SIN_SUCURSAL", "BODEGA_CENTRAL"])]
    serie = v.groupby("fecha")["valor_total"].sum()
    return serie[serie > 0]


def marcas_dw(dw):
    return pd.read_csv(dw / "dim_tiempo.csv", parse_dates=["fecha"], encoding="utf-8-sig").set_index("fecha")


def etapa_tramos(args, salida):
    mlflow = mlflow_cliente()
    exigir_preregistro(mlflow)
    assert runs_previos(mlflow, "tramos").empty or args.repetir, "los tramos ya están registrados"
    serie = venta_negocio(args.dw)
    serie = serie[(serie.index >= TRAMOS_DESDE) & (serie.index <= TRAMOS_HASTA)]
    tramos = dp.estimar_tramos(serie, marcas_dw(args.dw))
    parametros = json.loads(hold.RUTA_PARAMETROS.read_text())
    eventos = dp.eventos_a(parametros["eventos_calendario"], tramos)
    tramos.to_csv(salida / "tramos.csv", index=False)
    (salida / "eventos_calendario_A.json").write_text(json.dumps(eventos, ensure_ascii=False, indent=2))
    print(f"días hábiles {serie.index.min().date()} a {serie.index.max().date()}: {len(serie)}")
    print(tramos.round(3).to_string(index=False))
    with mlflow.start_run(run_name="tramos") as run:
        mlflow.set_tags({"hu": "INV-75", "etapa": "tramos", "commit": hold.commit_actual(),
                         "metodo": "regresión conjunta del notebook 03 (MCO sobre el log del valor diario del negocio)"})
        mlflow.log_params({"dias_desde": TRAMOS_DESDE, "dias_hasta": TRAMOS_HASTA, "n_dias": len(serie),
                           "incluidos": ", ".join(tramos.loc[tramos["incluido"], "tramo"]) or "ninguno"})
        for t in tramos.to_dict("records"):
            clave = t["tramo"].split(" (")[0].lower().replace(" ", "_").replace("í", "i")
            for k in ("factor", "ic_bajo", "ic_alto"):
                if not np.isnan(t[k]):
                    mlflow.log_metric(f"{clave}_{k}", t[k])
        mlflow.log_artifact(str(salida / "tramos.csv"))
        mlflow.log_artifact(str(salida / "eventos_calendario_A.json"))
        print(f"MLflow: run tramos = {run.info.run_id}")


# ── Etapa: variables de A y B en la matriz ───────────
def etapa_variables(args, salida):
    t0 = time.time()
    eventos_a = json.loads((salida / "eventos_calendario_A.json").read_text())
    parametros = json.loads(hold.RUTA_PARAMETROS.read_text())
    params_a = {**parametros, "eventos_calendario": eventos_a}
    m = pd.read_parquet(args.dw / "exploracion_2026" / "matriz_exploracion.parquet")
    netas = hold.ventas_netas(args.dw)
    habiles = pd.DatetimeIndex(sorted(netas["fecha"].unique()))
    marcas = marcas_dw(args.dw)
    calendario = Calendario(habiles=habiles, marcas=marcas)
    pago = dp.marcas_de_pago(marcas)
    filas = []
    for origen in sorted(m["fecha_origen"].unique()):
        dias = calendario.proximos_habiles(origen, ex.HORIZONTE)
        vigente = factor_calendario(calendario, origen, parametros)
        filas.append({"fecha_origen": origen, COL_FACTOR_A: factor_calendario(calendario, origen, params_a),
                      "factor_vigente_recalculado": vigente, **dp.variables_b(pago, dias)})
    por_origen = pd.DataFrame(filas)
    # la matriz de la exploración ya trae frac_prima (MARCAS_VENTANA de exploracion_2026): debe coincidir con la de B
    repetidas = [c for c in dp.FEATURES_B if c in m.columns]
    m = m.rename(columns={c: f"{c}_exploracion" for c in repetidas})
    m = m.merge(por_origen, on="fecha_origen", how="left", validate="many_to_one")
    for c in repetidas:
        d = float(np.nanmax(np.abs(m[c] - m[f"{c}_exploracion"])))
        assert d < 1e-9, f"{c} de B no coincide con la de la exploración: {d}"
        print(f"{c}: igual a la de la exploración (máx |dif| {d:.1e})")
    dif = float(np.nanmax(np.abs(m["factor_vigente_recalculado"] - m["factor_calendario_ventana"])))
    assert dif < 1e-9, f"el factor vigente recalculado no coincide con el de la matriz: {dif}"
    m = m.drop(columns=["factor_vigente_recalculado", *[f"{c}_exploracion" for c in repetidas]])
    m.to_parquet(salida / "matriz.parquet", index=False)
    print(f"{len(por_origen)} orígenes; factor vigente recalculado = matriz (máx |dif| {dif:.1e})")
    print(por_origen[[COL_FACTOR_A, *dp.FEATURES_B]].describe().round(3).to_string())
    print(f"listo en {time.time() - t0:.0f} s")


# ── Candidatos ───────────────────────────────────────
def especificacion(features_base):
    con_a = [COL_FACTOR_A if f == "factor_calendario_ventana" else f for f in features_base]
    assert con_a != features_base, "el paquete no usa factor_calendario_ventana"
    return {"P0": ("lgb", features_base), "A": ("lgb", con_a), "B": ("lgb", features_base + dp.FEATURES_B)}


def leer_intermitente(salida):
    m = pd.read_parquet(salida / "matriz.parquet")
    return m[m["rama"] == "intermitente"].reset_index(drop=True)


# ── Etapa: búsqueda ──────────────────────────────────
def etapa_busqueda(args, salida):
    t0 = time.time()
    pre = json.loads(RUTA_PREREGISTRO.read_text())
    mlflow = mlflow_cliente()
    exigir_preregistro(mlflow)
    assert not runs_previos(mlflow, "tramos").empty, "falta la etapa tramos"
    previos = runs_previos(mlflow, "busqueda")
    assert previos.empty or args.repetir, "la búsqueda ya está registrada; repetirla exige --repetir con el motivo"
    congelado = expl.cargar_paquetes()["intermitente"]
    hparams = congelado["hparams"]
    specs = especificacion(list(congelado["features"]))
    inter = leer_intermitente(salida)
    pruebas = []
    for fold in pre["particiones"]["busqueda"]:
        tr, te = ex.particion(inter["fecha_origen"], inter["fin_ventana"], fold["origenes_desde"], fold["origenes_hasta"])
        d_tr, d_te = inter[tr], inter[te].copy()
        print(f"{fold['periodo']}: entrenamiento {len(d_tr):,} filas (hasta {d_tr['fin_ventana'].max().date()}), "
              f"prueba {len(d_te):,} filas en {d_te['fecha_origen'].nunique()} orígenes")
        for cid, spec in specs.items():
            t1 = time.time()
            modelo = expl.entrenar(cid, spec, d_tr, hparams)
            d_te[f"p50_{cid}"], d_te[f"pneg_{cid}"] = expl.predecir(modelo, d_te)
            print(f"  {cid}: {time.time() - t1:.0f} s")
        d_te["p50_congelado"], d_te["pneg_congelado"] = hold.predecir_lote(congelado, d_te)
        d_te["periodo"] = fold["periodo"]
        pruebas.append(d_te)
    prueba = pd.concat(pruebas, ignore_index=True)
    prueba.to_parquet(salida / "busqueda_predicciones.parquet", index=False)
    for cid in [*specs, "congelado"]:
        prueba[f"costo_{cid}"] = expl.costo(prueba["y"], prueba[f"pneg_{cid}"])

    tabla, comparaciones = [], []
    for cid in specs:
        fila = dict(id=cid, costo=float(prueba[f"costo_{cid}"].sum()), wape=ev.wape(prueba["y"], prueba[f"p50_{cid}"]),
                    cobertura=float((prueba["y"] <= prueba[f"pneg_{cid}"]).mean()))
        for p, g in prueba.groupby("periodo", sort=True):
            fila[f"costo_{p}"] = float(g[f"costo_{cid}"].sum())
            fila[f"wape_{p}"] = ev.wape(g["y"], g[f"p50_{cid}"])
            fila[f"cobertura_{p}"] = float((g["y"] <= g[f"pneg_{cid}"]).mean())
        if cid != "P0":
            c = ev.mejora_perdida_con_ic(prueba, prueba[f"costo_{cid}"], prueba["costo_P0"], B, SEMILLA)
            w = ev.mejora_con_ic(prueba, "y", f"p50_{cid}", "p50_P0", B, SEMILLA)
            f3 = prueba[prueba["periodo"] == "F3"]
            c3 = ev.mejora_perdida_con_ic(f3, f3[f"costo_{cid}"], f3["costo_P0"], B, SEMILLA)
            fila |= dict(costo_vs_P0=c["mejora_rel"], costo_ic_bajo=c["ic_bajo"], costo_ic_alto=c["ic_alto"],
                         wape_vs_P0=w["mejora_rel"], wape_ic_bajo=w["ic_bajo"], wape_ic_alto=w["ic_alto"],
                         mejora_costo_F3=c3["mejora_rel"], costo_F3_ic_bajo=c3["ic_bajo"], costo_F3_ic_alto=c3["ic_alto"])
            for p in ("F1", "F2"):
                g = prueba[prueba["periodo"] == p]
                fila[f"mejora_costo_{p}"] = ev.mejora_perdida_con_ic(g, g[f"costo_{cid}"], g["costo_P0"], B, SEMILLA)["mejora_rel"]
            comparaciones.append(fila)
        tabla.append(fila)
    elegido, detalle = dp.regla_seleccion(comparaciones)
    tabla = pd.DataFrame(tabla)
    por_mes = (prueba.assign(mes=prueba["fecha_origen"].dt.to_period("M").astype(str))
               .groupby("mes")[[f"costo_{c}" for c in specs]].sum())
    for cid in ("A", "B"):
        por_mes[f"mejora_{cid}"] = 1 - por_mes[f"costo_{cid}"] / por_mes["costo_P0"]
    tabla.to_csv(salida / "busqueda_candidatos.csv", index=False)
    detalle.to_csv(salida / "busqueda_seleccion.csv", index=False)
    por_mes.to_csv(salida / "busqueda_por_mes.csv")
    seleccion = dict(elegido=elegido, fecha=pd.Timestamp.now().isoformat(timespec="seconds"),
                     regla=pre["regla_seleccion"], candidatos=tabla.to_dict("records"))
    (salida / "seleccion.json").write_text(json.dumps(hold.a_json(seleccion), ensure_ascii=False, indent=2))
    pd.set_option("display.width", 250)
    columnas = ["id", "costo", "wape", "cobertura", "costo_vs_P0", "costo_ic_bajo", "costo_ic_alto", "wape_vs_P0",
                "wape_ic_alto", "mejora_costo_F1", "mejora_costo_F2", "mejora_costo_F3"]
    print(tabla[[c for c in columnas if c in tabla]].to_string(index=False))
    print(por_mes[["mejora_A", "mejora_B"]].round(4).to_string())
    print(f"\nELEGIDO: {elegido}")
    with mlflow.start_run(run_name="busqueda") as run:
        mlflow.set_tags({"hu": "INV-75", "etapa": "busqueda", "elegido": elegido, "commit": hold.commit_actual(),
                         "intento": str(len(previos) + 1), "confirmacion_tocada": "no",
                         **({"motivo_repeticion": args.repetir} if args.repetir else {})})
        mlflow.log_params({"periodos": "F1 2025-07..12, F2 2026-01..02, F3 2026-03..05-03", "n_filas_prueba": len(prueba),
                           "n_origenes_prueba": prueba["fecha_origen"].nunique(), "bootstrap": f"productos, B={B}, semilla={SEMILLA}"})
        for fila in tabla.to_dict("records"):
            for k, v in fila.items():
                if k != "id" and isinstance(v, (int, float)) and not np.isnan(v):
                    mlflow.log_metric(f"{fila['id']}_{k}", float(v))
        for a in ("seleccion.json", "busqueda_candidatos.csv", "busqueda_seleccion.csv", "busqueda_por_mes.csv"):
            mlflow.log_artifact(str(salida / a))
        print(f"MLflow: run busqueda = {run.info.run_id}")
    print(f"listo en {time.time() - t0:.0f} s")


# ── Etapa: confirmación ──────────────────────────────
def etapa_confirmacion(args, salida):
    t0 = time.time()
    pre = json.loads(RUTA_PREREGISTRO.read_text())
    mlflow = mlflow_cliente()
    assert not runs_previos(mlflow, "busqueda").empty and (salida / "seleccion.json").is_file(), \
        "la selección no está registrada: primero la etapa busqueda"
    elegido = json.loads((salida / "seleccion.json").read_text())["elegido"]
    assert elegido != "P0", "ningún candidato cumplió la regla de selección: no se corre la confirmación"
    previos = runs_previos(mlflow, "confirmacion")
    assert previos.empty or args.repetir, "la confirmación se corre una sola vez; repetirla exige --repetir con el motivo"
    congelado = expl.cargar_paquetes()["intermitente"]
    specs = especificacion(list(congelado["features"]))
    conf = pre["particiones"]["confirmacion"]
    inter = leer_intermitente(salida)
    tr, te = ex.particion(inter["fecha_origen"], inter["fin_ventana"], conf["origenes_desde"], conf["origenes_hasta"])
    d_tr, d_te = inter[tr], inter[te].copy()
    n_orig = d_te["fecha_origen"].nunique()
    assert n_orig == conf["origenes_esperados"] >= pre["minimo_origenes_confirmacion"], f"orígenes de confirmación: {n_orig}"
    print(f"confirmación: entrenamiento {len(d_tr):,} filas (hasta {d_tr['fin_ventana'].max().date()}), "
          f"prueba {len(d_te):,} filas en {n_orig} orígenes; elegido {elegido}")
    modelos = {c: expl.entrenar(c, specs[c], d_tr, congelado["hparams"]) for c in (elegido, "P0")}
    for c, m in modelos.items():
        d_te[f"p50_{c}"], d_te[f"pneg_{c}"] = expl.predecir(m, d_te)
    d_te["p50_congelado"], d_te["pneg_congelado"] = hold.predecir_lote(congelado, d_te)
    for c in [*modelos, "congelado"]:
        d_te[f"costo_{c}"] = expl.costo(d_te["y"], d_te[f"pneg_{c}"])
    d_te.to_parquet(salida / "confirmacion_predicciones.parquet", index=False)

    def comparar(c, contra):
        return ex.reglas_confirmacion(ev.mejora_perdida_con_ic(d_te, d_te[f"costo_{c}"], d_te[f"costo_{contra}"], B, SEMILLA),
                                      ev.mejora_con_ic(d_te, "y", f"p50_{c}", f"p50_{contra}", B, SEMILLA),
                                      expl.coberturas(d_te, f"pneg_{c}"))
    principal = comparar(elegido, "P0")
    contexto = {f"{elegido}_vs_congelado": comparar(elegido, "congelado"), "P0_vs_congelado": comparar("P0", "congelado")}
    veredicto = "se_adopta" if principal["cumple"] else "no_se_adopta"
    resumen = dict(elegido=elegido, veredicto=veredicto, n_origenes=n_orig, n_filas=len(d_te),
                   advertencias=pre["advertencias"], principal={k: v for k, v in principal.items() if k != "detalle_e3"},
                   coberturas_elegido=principal["detalle_e3"].to_dict("records"),
                   contexto={k: {kk: vv for kk, vv in v.items() if kk != "detalle_e3"} for k, v in contexto.items()})
    (salida / "confirmacion.json").write_text(json.dumps(hold.a_json(resumen), ensure_ascii=False, indent=2))
    print(json.dumps(hold.a_json({k: resumen[k] for k in ("elegido", "veredicto", "principal", "contexto", "coberturas_elegido")}),
                     ensure_ascii=False, indent=1))
    with mlflow.start_run(run_name="confirmacion") as run:
        mlflow.set_tags({"hu": "INV-75", "etapa": "confirmacion", "elegido": elegido, "veredicto": veredicto,
                         "commit": hold.commit_actual(), "intento": str(len(previos) + 1),
                         **({"motivo_repeticion": args.repetir} if args.repetir else {})})
        mlflow.log_params({"origenes": f"{conf['origenes_desde']} a {conf['origenes_hasta']} ({n_orig})", "n_filas": len(d_te),
                           "entrenamiento_hasta": str(d_tr["fin_ventana"].max().date())})
        metricas = {"E1": float(principal["E1"]), "E2": float(principal["E2"]), "E3": float(principal["E3"]),
                    "mejora_costo_vs_P0": principal["mejora_costo"], "costo_ic_bajo": principal["costo_ic"][0],
                    "costo_ic_alto": principal["costo_ic"][1], "mejora_wape_vs_P0": principal["mejora_wape"],
                    "wape_ic_bajo": principal["wape_ic"][0], "wape_ic_alto": principal["wape_ic"][1]}
        metricas |= {f"cobertura_{f['estrato'] or 'rama'}": f["cobertura"] for f in principal["detalle_e3"].to_dict("records")}
        metricas |= {f"{k}_mejora_costo": v["mejora_costo"] for k, v in contexto.items()}
        mlflow.log_metrics({k: float(v) for k, v in metricas.items() if v is not None and not np.isnan(v)})
        mlflow.log_artifact(str(salida / "confirmacion.json"))
        print(f"MLflow: run confirmacion = {run.info.run_id}")
    print(f"listo en {time.time() - t0:.0f} s")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("etapa", choices=["bodega", "preregistro", "tramos", "variables", "busqueda", "confirmacion"])
    ap.add_argument("--dw", type=Path, default=DW_DEFECTO)
    ap.add_argument("--repetir", help="motivo para repetir una etapa ya registrada (queda en MLflow)")
    args = ap.parse_args()
    args.dw = args.dw.resolve()
    if args.etapa == "bodega":
        etapa_bodega(args.dw)
        return
    if args.etapa == "preregistro":
        etapa_preregistro(args)
        return
    salida = args.dw / "dias_de_pago"
    salida.mkdir(exist_ok=True)
    {"tramos": etapa_tramos, "variables": etapa_variables, "busqueda": etapa_busqueda,
     "confirmacion": etapa_confirmacion}[args.etapa](args, salida)


if __name__ == "__main__":
    main()
