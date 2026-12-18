#!/usr/bin/env python3
"""
INV-80 — Evaluación preregistrada de los modelos de 7 y 30 días hábiles (docs/INV-80-requerimientos.md).
Sigue `preregistro_horizontes_2026.json` (en git y en MLflow, run `preregistro_horizontes_v1`, antes de armar las matrices
de 7 y 30 días o entrenar nada). Identificadores del JSON, el código y MLflow:
    candidato   la receta de hoy entrenada con el objetivo de 7 o 30 días (base nivel × horizonte + 1).
    referencia  la receta de 15 días reentrenada en cada corte con los mismos datos: reparto (7) o ventanas encadenadas (30).
    criterios   E1 costo con IC95 por encima de 0; E2 WAPE no peor; E3 cobertura a ±0,05 por rama y estrato.
Etapas, en orden:
    preregistro   sube el JSON a MLflow (exige que esté en git sin cambios).
    matrices      las matrices de 15, 7 y 30 días con `armar_matriz` de la receta (un origen cada 15 días hábiles) y, en las
                  de 7 y 30, las columnas de la referencia (el factor de calendario y la venta del año anterior de las
                  ventanas de 15 que usa el reparto o el encadenado).
    evaluacion    --horizonte 7|30: el walk-forward de los últimos 12 orígenes en tres cortes, las reglas y su registro.
    exportacion   el paquete de cada horizonte que entró (las tres ramas, con todas las filas sin máscara), sus parámetros
                  y metadatos en models/, y SHA256SUMS al día.
Las filas quedan en `<dw>/horizontes/`, fuera de git; a MLflow van solo agregados.
Uso, desde la raíz del repo, con MLflow en el 5000:
    python notebooks/22_horizontes.py preregistro | matrices | exportacion
    python notebooks/22_horizontes.py evaluacion --horizonte 7
"""
import argparse
import hashlib
import importlib
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(RAIZ / "ml_service"))
import evaluar_nivel1 as ev  # noqa: E402
import exploracion_2026 as ex  # noqa: E402
import joblib  # noqa: E402
import pandas as pd  # noqa: E402
import reentrenamiento as re_  # noqa: E402
import reentrenar_nivel1 as receta  # noqa: E402
import temporada as tp  # noqa: E402
from exportar_modelos_nivel1 import ALPHA_NEGOCIO, COSTOS_SUPUESTOS, _alpha_negocio_de  # noqa: E402
from exportar_modelos_nivel1_v2 import entrenar_baseline  # noqa: E402

from prediccion.features import factor_calendario  # noqa: E402
from prediccion.motor import predecir_lote  # noqa: E402

expl = importlib.import_module("17_exploracion_2026")

RUTA_PREREGISTRO = Path(__file__).resolve().parent / "preregistro_horizontes_2026.json"
EXPERIMENTO = "EDA-fix-nivel1-22-horizontes-2026"
RUN_PREREGISTRO = "preregistro_horizontes_v1"
DW_DEFECTO = RAIZ / "data" / "processed_real" / "operacion_2026-09-30"
MODELOS = RAIZ / "models"
SEMILLA, B = expl.SEMILLA, expl.B
H_REF = ex.HORIZONTE
HORIZONTES = (7, 30)
SUAVES = ("suave_no_perecedero", "suave_perecedero")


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


def vigente():
    """El paquete de 15 días de la rama intermitente: sus features y sus hiperparámetros son la receta de los tres horizontes."""
    return joblib.load(MODELOS / "nivel1_intermitente.joblib")


def especificacion():
    return ("lgb", receta.features_receta(vigente()["features"]))


# ── Etapa: preregistro ───────────────────────────────
def etapa_preregistro(args, salida):
    mlflow = mlflow_cliente()
    assert runs_previos(mlflow, RUN_PREREGISTRO).empty, "el preregistro ya está en MLflow"
    rel = RUTA_PREREGISTRO.relative_to(RAIZ)
    sucio = subprocess.run(["git", "-C", str(RAIZ), "status", "--porcelain", str(rel)], capture_output=True, text=True).stdout
    assert not sucio.strip(), f"{rel} tiene cambios sin commit: el preregistro debe estar en git tal cual"
    commit = subprocess.run(["git", "-C", str(RAIZ), "log", "-1", "--format=%h", "--", str(rel)],
                            capture_output=True, text=True).stdout.strip()
    assert commit, f"{rel} no está en git"
    pre = preregistro()
    with mlflow.start_run(run_name=RUN_PREREGISTRO) as run:
        mlflow.set_tags({"hu": "INV-80", "fase": "22-horizontes-2026", "etapa": "preregistro", "commit_preregistro": commit,
                         "fecha_preregistro": pre["fecha_preregistro"],
                         "estado": "antes de armar las matrices de 7 y 30 días y de entrenar"})
        mlflow.log_artifact(str(RUTA_PREREGISTRO))
        print(f"MLflow: run {RUN_PREREGISTRO} = {run.info.run_id} (preregistro en el commit {commit})")


# ── Etapa: matrices ──────────────────────────────────
def columnas_referencia(filas, contexto, horizonte):
    """Para cada fila de la matriz de `horizonte` días, el factor de calendario y la venta del año anterior de la ventana de 15
    días que empieza en el origen (`factor_15`, `venta_aa_15`) y, con 30 días, los de la ventana siguiente (`factor_w2`,
    `venta_aa_w2`): las entradas del modelo de 15 días para el reparto y las ventanas encadenadas."""
    cal, habiles, pares, acum = contexto["calendario"], contexto["habiles"], contexto["pares"], contexto["acum_aa"]
    p15 = {**contexto["parametros"], "horizonte": H_REF}
    partes = []
    for origen in sorted(filas["fecha_origen"].unique()):
        origen = pd.Timestamp(origen)
        dias15 = cal.proximos_habiles(origen, H_REF)
        d = {"par": pares, "fecha_origen": origen, "factor_15": factor_calendario(cal, origen, p15),
             "venta_aa_15": tp.venta_anio_anterior(acum, habiles, dias15[0], dias15[-1])}
        if horizonte > H_REF:
            dias = cal.proximos_habiles(origen, 2 * H_REF)
            d["factor_w2"] = factor_calendario(cal, dias[H_REF - 1], p15)
            d["venta_aa_w2"] = tp.venta_anio_anterior(acum, habiles, dias[H_REF], dias[-1])
        partes.append(pd.DataFrame(d))
    return filas.merge(pd.concat(partes, ignore_index=True), on=["par", "fecha_origen"], how="left", validate="one_to_one")


def etapa_matrices(args, salida):
    mlflow = mlflow_cliente()
    exigir(mlflow, RUN_PREREGISTRO)
    parametros = json.loads((MODELOS / "nivel1_parametros_features.json").read_text())
    # --horizonte: solo esa matriz (desviación 1 del protocolo: la de 7 días con la venta del año anterior corregida)
    ruta_info = salida / "matrices.json"
    infos = {int(k): v for k, v in json.loads(ruta_info.read_text()).items()} if args.horizonte and ruta_info.is_file() else {}
    for h in ((args.horizonte,) if args.horizonte else (H_REF, *HORIZONTES)):
        print(f"== matriz de {h} días")
        filas, info, _, contexto = receta.armar_matriz(args.dw, parametros, h)
        if h != H_REF:
            filas = columnas_referencia(filas, contexto, h)
        filas.to_parquet(salida / f"matriz_h{h}.parquet", index=False)
        infos[h] = info
        print(f"   {info['filas']:,} filas, {info['origenes']} orígenes hasta {info['ultimo_origen']} ({info['segundos']} s)")
    # la de 15 debe ser la del reentrenamiento programado (el refactor de armar_matriz no cambia nada)
    cache = Path.home() / ".cache" / "inventaio" / "reentrenamiento" / "matriz.parquet"
    igual = None
    if cache.is_file() and not args.horizonte:
        a = pd.read_parquet(cache)
        b = pd.read_parquet(salida / f"matriz_h{H_REF}.parquet")[a.columns]
        igual = bool(len(a) == len(b) and a.reset_index(drop=True).equals(b.reset_index(drop=True)))
        print(f"   matriz de 15 igual a la del reentrenamiento del {pd.Timestamp(cache.stat().st_mtime, unit='s').date()}: {igual}")
    (salida / "matrices.json").write_text(json.dumps({str(k): v for k, v in infos.items()}, ensure_ascii=False, indent=2))
    with mlflow.start_run(run_name="matrices" if not args.horizonte else f"matriz_h{args.horizonte}_{args.motivo or 'repetida'}"):
        mlflow.set_tags({"hu": "INV-80", "etapa": "matrices", **({"igual_a_la_receta": str(igual)} if igual is not None else {}),
                         **({"motivo": args.motivo} if args.motivo else {})})
        for h, info in infos.items():
            mlflow.log_metrics({f"filas_h{h}": info["filas"], f"origenes_h{h}": info["origenes"],
                                f"enmascaradas_h{h}": info["filas_enmascaradas"]})
        mlflow.log_artifact(str(salida / "matrices.json"))


# ── Etapa: evaluación ────────────────────────────────
def entrada_15(d, col_factor, col_venta):
    """Las filas con las variables de una ventana de 15 días: el factor y la venta del año anterior relativa a la base de 15."""
    x = d.copy()
    x["factor_calendario_ventana"] = d[col_factor]
    x["venta_aa_rel"] = d[col_venta] / (d["nivel_medio_60d"] * H_REF + 1.0)
    return x


def referencia(modelo15, d, horizonte):
    """(mediana, cuantil de negocio) de lo que se usa hoy para un rango de `horizonte` días: el reparto de la ventana de 15
    (7 días) o la suma de las dos ventanas encadenadas (30 días)."""
    p50, pneg = expl.predecir(modelo15, entrada_15(d, "factor_15", "venta_aa_15"))
    if horizonte < H_REF:
        return p50 * horizonte / H_REF, pneg * horizonte / H_REF
    p50b, pnegb = expl.predecir(modelo15, entrada_15(d, "factor_w2", "venta_aa_w2"))
    return p50 + p50b, pneg + pnegb


def estratos_de(filas):
    return {(c, s): e for c, s, e in filas[["codigo_item", "sucursal", "estrato"]].drop_duplicates().itertuples(index=False)}


def etapa_evaluacion(args, salida):
    h = args.horizonte
    assert h in HORIZONTES, f"--horizonte debe ser uno de {HORIZONTES}"
    mlflow = mlflow_cliente()
    exigir(mlflow, RUN_PREREGISTRO, "matrices")
    nombre = f"evaluacion_h{h}"
    assert runs_previos(mlflow, nombre).empty or args.repetir, f"{nombre} ya está registrada; repetirla exige --repetir"
    t0 = time.time()
    hparams, spec = vigente()["hparams"], especificacion()
    mh = pd.read_parquet(salida / f"matriz_h{h}.parquet")
    m15 = pd.read_parquet(salida / f"matriz_h{H_REF}.parquet")
    estratos = estratos_de(mh)
    inter, inter15 = mh[mh["rama"] == "intermitente"].reset_index(drop=True), m15[m15["rama"] == "intermitente"].reset_index(drop=True)
    partes, suaves = [], []
    for desde, hasta in re_.cortes_walk_forward(inter["fecha_origen"]):
        tr, te = ex.particion(inter["fecha_origen"], inter["fin_ventana"], desde, hasta)
        tr15, _ = ex.particion(inter15["fecha_origen"], inter15["fin_ventana"], desde, hasta)
        t1 = time.time()
        cand = expl.entrenar(f"h{h}", spec, inter[tr & ~inter["enmascarada"].to_numpy()], hparams, horizonte=h)
        ref = expl.entrenar("ref15", spec, inter15[tr15 & ~inter15["enmascarada"].to_numpy()], hparams, horizonte=H_REF)
        d = inter[te].copy()
        d["p50_cand"], d["pneg_cand"] = expl.predecir(cand, d)
        d["p50_ref"], d["pneg_ref"] = referencia(ref, d, h)
        d["corte"] = str(desde.date())
        partes.append(d)
        print(f"   corte {desde.date()} a {hasta.date()}: entrenamiento {int(tr.sum()):,} filas (referencia {int(tr15.sum()):,}), "
              f"prueba {len(d):,} ({time.time() - t1:.0f} s)")
        for rama in SUAVES:
            s = mh[mh["rama"] == rama].reset_index(drop=True)
            str_, ste = ex.particion(s["fecha_origen"], s["fin_ventana"], desde, hasta)
            entren = s[str_ & ~s["enmascarada"].to_numpy()].assign(**{receta.TARGET: lambda x: x["y"]})
            if entren.empty or not ste.any():
                continue
            base = entrenar_baseline(entren, rama, estratos, horizonte=h)
            prueba = s[ste].copy()
            prueba["pneg"] = predecir_lote(base, prueba)[1]
            suaves.append(prueba[["rama", "codigo_item", "sucursal", "fecha_origen", "estrato", "y", "pneg"]])
    d = pd.concat(partes, ignore_index=True)
    d["costo_cand"], d["costo_ref"] = expl.costo(d["y"], d["pneg_cand"]), expl.costo(d["y"], d["pneg_ref"])
    regla = ex.reglas_confirmacion(ev.mejora_perdida_con_ic(d, d["costo_cand"], d["costo_ref"], B, SEMILLA),
                                   ev.mejora_con_ic(d, "y", "p50_cand", "p50_ref", B, SEMILLA), expl.coberturas(d, "pneg_cand"))
    cob_ref = pd.DataFrame(expl.coberturas(d, "pneg_ref"))
    cob_suaves = pd.DataFrame()
    if suaves:
        s = pd.concat(suaves, ignore_index=True)
        cob_suaves = (s.assign(cubre=s["y"] <= s["pneg"]).groupby("rama")
                      .agg(n_filas=("y", "size"), cobertura=("cubre", "mean")).reset_index())
    resultado = dict(horizonte=h, entra=regla["cumple"], E1=regla["E1"], E2=regla["E2"], E3=regla["E3"],
                     mejora_costo=regla["mejora_costo"], costo_ic=regla["costo_ic"], mejora_wape=regla["mejora_wape"],
                     wape_ic=regla["wape_ic"], coberturas=regla["detalle_e3"].to_dict("records"),
                     coberturas_referencia=cob_ref.to_dict("records"), coberturas_suaves=cob_suaves.to_dict("records"),
                     n_filas=int(len(d)), n_productos=int(d["codigo_item"].nunique()),
                     origenes=[str(o.date()) for o in sorted(d["fecha_origen"].unique())],
                     costo_total={"candidato": float(d["costo_cand"].sum()), "referencia": float(d["costo_ref"].sum())},
                     segundos=round(time.time() - t0))
    d.drop(columns=[c for c in d.columns if c.startswith(("frac_", "es_"))], errors="ignore").to_parquet(salida / f"{nombre}.parquet", index=False)
    (salida / f"{nombre}.json").write_text(json.dumps(receta.hold.a_json(resultado), ensure_ascii=False, indent=2))
    with mlflow.start_run(run_name=nombre):
        mlflow.set_tags({"hu": "INV-80", "etapa": "evaluacion", "horizonte": str(h), "veredicto": "entra" if regla["cumple"] else "no entra",
                         **({"motivo": args.motivo} if args.motivo else {})})
        mlflow.log_metrics({"mejora_costo": regla["mejora_costo"], "costo_ic_bajo": regla["costo_ic"][0], "costo_ic_alto": regla["costo_ic"][1],
                            "mejora_wape": regla["mejora_wape"], "wape_ic_bajo": regla["wape_ic"][0], "wape_ic_alto": regla["wape_ic"][1],
                            "E1": float(regla["E1"]), "E2": float(regla["E2"]), "E3": float(regla["E3"]), "n_filas": len(d)})
        for c in regla["detalle_e3"].to_dict("records"):
            mlflow.log_metric(f"cobertura_{c['estrato'] or 'rama'}", float(c["cobertura"]))
        for c in cob_ref.to_dict("records"):
            mlflow.log_metric(f"cobertura_referencia_{c['estrato'] or 'rama'}", float(c["cobertura"]))
        mlflow.log_artifact(str(salida / f"{nombre}.json"))
    print(f"\n{h} días: {'ENTRA' if regla['cumple'] else 'NO ENTRA'} · costo {regla['mejora_costo']:+.2%} "
          f"[{regla['costo_ic'][0]:+.2%}; {regla['costo_ic'][1]:+.2%}] · WAPE {regla['mejora_wape']:+.2%} "
          f"[{regla['wape_ic'][0]:+.2%}; {regla['wape_ic'][1]:+.2%}] · E1 {regla['E1']} E2 {regla['E2']} E3 {regla['E3']}")
    print(regla["detalle_e3"].to_string(index=False))
    print("cobertura de la referencia:\n" + cob_ref.to_string(index=False))
    if not cob_suaves.empty:
        print("ramas suaves (base de hoy):\n" + cob_suaves.to_string(index=False))


# ── Etapa: exportación ───────────────────────────────
def huella(ruta):
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def etapa_exportacion(args, salida):
    mlflow = mlflow_cliente()
    entran = []
    for h in (args.horizonte,) if args.horizonte else HORIZONTES:
        exigir(mlflow, f"evaluacion_h{h}")
        r = json.loads((salida / f"evaluacion_h{h}.json").read_text())
        if r["entra"]:
            entran.append((h, r))
    if not entran:
        print("ningún horizonte entró: no hay paquetes que exportar")
        return
    parametros = json.loads((MODELOS / "nivel1_parametros_features.json").read_text())
    hparams, (_, features) = vigente()["hparams"], especificacion()
    info = json.loads((salida / "matrices.json").read_text())
    escritos = []
    for h, evaluacion in entran:
        m = pd.read_parquet(salida / f"matriz_h{h}.parquet")
        m[receta.TARGET] = m["y"]
        entren = m[~m["enmascarada"]]
        estratos = estratos_de(m)
        inter = entren[entren["rama"] == "intermitente"]
        mod = expl.entrenar("final", ("lgb", features), inter, hparams, horizonte=h)
        paquetes = {"intermitente": {
            "tipo": "relativo", "modelo_q50": mod["m50"], "modelo_qneg": mod["mneg"], "horizonte": h, "base_offset": 1.0,
            "offset_conformal_qneg": None, "hparams": hparams, "estrato_por_par": estratos,
            "offset_relativo_por_estrato": mod["offsets"], "offset_relativo_global": mod["offset_global"],
            "calibracion": {"metodo": "split-CQR por estrato (INV-62)", "fraccion_calib": 0.2, "corte_fecha_origen": mod["corte_calib"],
                            "n_calib_por_estrato": mod["n_calib"]}}}
        for rama in SUAVES:
            paquetes[rama] = entrenar_baseline(entren[entren["rama"] == rama], rama, estratos, horizonte=h)
        for rama, p in paquetes.items():
            p.update({"rama": rama, "alpha_negocio": _alpha_negocio_de(rama), "features": features, "target": f"target_demanda_{h}d",
                      "n_filas_entrenamiento": int((entren["rama"] == rama).sum())})
            ruta = MODELOS / f"nivel1_h{h}_{rama}.joblib"
            joblib.dump(p, ruta)
            escritos.append(ruta)
        ruta = MODELOS / f"nivel1_h{h}_parametros_features.json"
        ruta.write_text(json.dumps({**parametros, "horizonte": h, "features": features}, indent=2, ensure_ascii=False) + "\n")
        escritos.append(ruta)
        ruta = MODELOS / f"nivel1_h{h}_metadata.json"
        ruta.write_text(json.dumps({
            "hu": "INV-80", "horizonte": h, "fecha_generacion": datetime.now(UTC).isoformat(), "features": features,
            "costos": COSTOS_SUPUESTOS, "alpha_negocio": ALPHA_NEGOCIO, "matriz": info[str(h)],
            "evaluacion": {k: evaluacion[k] for k in ("mejora_costo", "costo_ic", "mejora_wape", "wape_ic", "n_filas", "origenes")},
            "ramas": {rama: {"archivo": f"nivel1_h{h}_{rama}.joblib", "tipo_modelo": p["tipo"], "alpha_negocio": p["alpha_negocio"],
                             "n_filas_entrenamiento": p["n_filas_entrenamiento"]} for rama, p in paquetes.items()},
            "nota": "Paquete de la evaluación preregistrada de INV-80 (notebooks/22_horizontes.py)."},
            indent=2, ensure_ascii=False, default=str) + "\n")
        escritos.append(ruta)
        print(f"   {h} días: paquete exportado ({len(inter):,} filas de la rama intermitente)")
    # SHA256SUMS: las líneas de siempre más las de los archivos nuevos, en orden
    sumas = MODELOS / "SHA256SUMS"
    lineas = {ln.split()[1]: ln for ln in sumas.read_text().splitlines() if ln.strip()}
    for ruta in escritos:
        lineas[ruta.name] = f"{huella(ruta)}  {ruta.name}"
    sumas.write_text("\n".join(lineas[k] for k in sorted(lineas)) + "\n")
    with mlflow.start_run(run_name="exportacion"):
        mlflow.set_tags({"hu": "INV-80", "etapa": "exportacion", "horizontes": ",".join(str(h) for h, _ in entran)})
        mlflow.log_dict({r.name: huella(r) for r in escritos}, "huellas.json")
    print(f"listo: {len(escritos)} archivos en models/ y SHA256SUMS al día")


ETAPAS = {"preregistro": etapa_preregistro, "matrices": etapa_matrices, "evaluacion": etapa_evaluacion,
          "exportacion": etapa_exportacion}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("etapa", choices=list(ETAPAS))
    ap.add_argument("--dw", type=Path, default=DW_DEFECTO)
    ap.add_argument("--horizonte", type=int)
    ap.add_argument("--repetir", action="store_true", help="repite una etapa ya registrada (anotar el motivo en la decisión)")
    ap.add_argument("--motivo", help="la desviación del protocolo que justifica repetir (queda como etiqueta en MLflow)")
    args = ap.parse_args()
    salida = args.dw / "horizontes"
    salida.mkdir(parents=True, exist_ok=True)
    ETAPAS[args.etapa](args, salida)


if __name__ == "__main__":
    main()
