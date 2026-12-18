#!/usr/bin/env python3
"""
INV-62 — Reentrenamiento programado de los modelos de pronóstico de Nivel 1 (docs/INV-62-requerimientos.md).

Lo dispara el temporizador de systemd (`scripts/reentrenar.sh`). El flujo de control es `reentrenamiento.orquestar`; aquí
están las operaciones reales:
- versión de los datos: fecha máxima y huella de `<dw>/fact_ventas.csv`; la última corrida terminada se lee de MLflow;
- matriz: orígenes cada 15 días hábiles hasta el último con la ventana completa, sobre los pares de las sucursales
  modeladas cuyo producto está en el catálogo del DW (catálogo vivo), con las features de la receta;
- evaluación: la regla de promoción walk-forward (últimos 12 orígenes, 3 cortes con purge) frente al modelo vigente;
- exportación: si pasa, los tres paquetes, los metadatos y `SHA256SUMS` en una rama local `reentrenamiento/AAAAMMDD`;
  el push y el PR los hace una persona;
- registro: un run por corrida en el experimento `INV-62-reentrenamiento-nivel1`.

Códigos de salida: 0 (sin datos nuevos, rechazado o promovible), 1 (error) y 2 (MLflow no responde).

    python notebooks/reentrenar_nivel1.py --dw RUTA_DW --repo RUTA_REPO
"""
import argparse
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluar_nivel1 as ev  # noqa: E402
import exploracion_2026 as ex  # noqa: E402
import joblib  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import reentrenamiento as re_  # noqa: E402
import temporada as tp  # noqa: E402
from exportar_modelos_nivel1 import ALPHA_NEGOCIO, COSTOS_SUPUESTOS, _alpha_negocio_de  # noqa: E402

hold = importlib.import_module("16_holdout_2026")
expl = importlib.import_module("17_exploracion_2026")

EXPERIMENTO = "INV-62-reentrenamiento-nivel1"
RAMAS = ("intermitente", "suave_no_perecedero", "suave_perecedero")
TARGET = "target_demanda_15d"
B, SEMILLA = 2000, 0
# Receta vigente (decisión del 18-nov): LightGBM relativo con las 14 features del paquete y la máscara de censura.
# Una feature se agrega aquí solo si una evaluación preregistrada lo decide. INV-81 (14-dic): la venta del año anterior
# en la ventana, relativa a la base del modelo (confirmada en la temporada 2025; docs/INV-81-requerimientos.md).
FEATURES_EXTRA = ["venta_aa_rel"]
# INV-80: un origen cada 15 días hábiles para los tres horizontes (decisión del usuario del 17-dic)
PASO_ORIGENES = 15
# INV-80: los horizontes que se reentrenan si tienen paquete vigente en models/
HORIZONTES_EXTRA = (7, 30)


def features_receta(vigentes):
    """Las features del vigente más las de la receta, sin repetir (un paquete ya promovido las trae)."""
    return list(dict.fromkeys([*vigentes, *FEATURES_EXTRA]))


def rejilla_horizonte(habiles, horizonte, paso=PASO_ORIGENES):
    """Índices de los orígenes, uno cada `paso` días hábiles hacia atrás desde el último con la ventana de `horizonte` días
    completa (INV-80: la misma rejilla de 15 para los tres horizontes). Con `horizonte` 15 son los de siempre
    (`ex.rejilla(habiles, ancla=último, hasta=último)`)."""
    ancla = len(habiles) - 1 - horizonte
    return np.arange(ancla % paso, ancla + 1, paso)


def armar_matriz(dw, parametros, horizonte=ex.HORIZONTE):
    """La matriz de la receta para un horizonte: orígenes de `rejilla_horizonte`, sobre los pares de las sucursales modeladas
    cuyo producto está en el catálogo del DW, con las features de `features_par` (el factor de calendario y la venta del año
    anterior en la ventana de `horizonte` días) y el objetivo `y` (las unidades de esa ventana). Devuelve (filas, info,
    estrato por par, contexto) con el contexto que necesitan las columnas de otras ventanas (INV-80)."""
    t0 = time.time()
    parametros = {**parametros, "horizonte": horizonte}
    netas = hold.ventas_netas(dw)
    habiles = pd.DatetimeIndex(sorted(netas["fecha"].unique()))
    marcas = pd.read_csv(dw / "dim_tiempo.csv", parse_dates=["fecha"]).set_index("fecha")
    calendario = hold.Calendario(habiles=habiles, marcas=marcas)
    idx = rejilla_horizonte(habiles, horizonte)
    ultimo = habiles[idx[-1]]                                              # último origen con la ventana completa
    span = np.array([(habiles[i + horizonte] - habiles[i + 1]).days + 1 for i in idx])
    idx = idx[span <= horizonte * hold.TOLERANCIA_EMPALME]
    tipos = pd.read_csv(dw / "dim_sucursal.csv").set_index("nombre")["tipo"]
    modeladas = set(tipos[tipos.isin(parametros["tipos_sucursal_modelo"])].index)
    productos = pd.read_csv(dw / "dim_producto.csv", dtype={"codigo_item": str}).set_index("codigo_item")
    netas = netas[netas["sucursal"].isin(modeladas) & netas["codigo_item"].isin(productos.index)]
    series = {k: pd.Series(g["cantidad"].to_numpy(), index=pd.DatetimeIndex(g["fecha"]))
              for k, g in netas.groupby(["codigo_item", "sucursal"], sort=True)}
    atributos = productos[list(parametros["condiciones_producto"].values())].to_dict("index")
    filas, _ = hold.construir_filas(series, atributos, calendario, habiles[idx], parametros)
    pares = [f"{c}|{s}" for c, s in series]
    clave = netas["codigo_item"] + "|" + netas["sucursal"]
    x = (netas.assign(par=clave).pivot_table(index="fecha", columns="par", values="cantidad", aggfunc="sum")
         .reindex(index=habiles, columns=pares).fillna(0.0).to_numpy(dtype=float))
    acumulada = np.cumsum(x, axis=0)
    acum_aa = tp.acumulada(x)
    extra = []
    for i in idx:
        origen = habiles[i]
        dias = calendario.proximos_habiles(origen, horizonte)
        # INV-81: sin dato (y no cero) cuando el año anterior cae en un hueco de la bodega; igual que el servicio
        venta_aa = tp.venta_anio_anterior(acum_aa, habiles, dias[0], dias[-1])
        extra.append(pd.DataFrame({"par": pares, "fecha_origen": origen, "y": x[i + 1:i + 1 + horizonte].sum(axis=0),
                                   "fin_ventana": habiles[i + horizonte], "venta_aa_matriz": venta_aa,
                                   "razon_aa": venta_aa / (ex.trail_anio_anterior(acumulada, habiles, origen, horizonte) + 1.0),
                                   "mes_origen": origen.month, "dias_naturales_ventana": (dias[-1] - origen).days,
                                   **ex.marcas_ventana(marcas, dias)}))
    filas["par"] = filas["codigo_item"] + "|" + filas["sucursal"]
    filas = filas.merge(pd.concat(extra, ignore_index=True), on=["par", "fecha_origen"], how="left", validate="one_to_one")
    # venta_aa y venta_aa_rel vienen de features_par, como en el servicio; la de la matriz debe ser la misma
    dif = (filas["venta_aa"] - filas["venta_aa_matriz"]).abs().max()
    assert (filas["venta_aa"].isna() == filas["venta_aa_matriz"].isna()).all() and not dif > 1e-9, \
        f"la venta del año anterior de las features difiere de la de la matriz: {dif}"
    filas = filas.drop(columns="venta_aa_matriz")
    filas["rama"] = [hold.determinar_rama(r) for r in filas[["familia_modelo", "cond2_perecedero"]].to_dict("records")]
    # estratos al corte (últimos 365 días hábiles) y máscara de censura con la foto del DW
    vol = pd.Series(x[-365:].sum(axis=0), index=list(series))
    estrato_por_par = re_.estratos_al_corte(vol)
    filas["estrato"] = [estrato_por_par.get((c, s), "cola") for c, s in zip(filas["codigo_item"], filas["sucursal"])]
    inv = pd.read_csv(dw / "fact_inventario.csv", dtype={"codigo_item": str}, parse_dates=["fecha"])
    fecha_foto = inv["fecha"].max()
    ultima = (netas[netas["fecha"] <= fecha_foto].groupby(["codigo_item", "sucursal"], as_index=False)["fecha"].max()
              .rename(columns={"fecha": "ultima"}))
    foto = inv[inv["fecha"] == fecha_foto].rename(columns={"stock_disponible": "cantidad"})
    eventos = re_.eventos_censura(foto[["codigo_item", "sucursal", "cantidad"]], ultima, fecha_foto, habiles)
    filas["enmascarada"] = re_.mascara_censura(filas, eventos)
    info = dict(origenes=int(len(idx)), filas=int(len(filas)), corte=str(habiles[-1].date()), horizonte=horizonte,
                ultimo_origen=str(ultimo.date()), foto_inventario=str(fecha_foto.date()),
                filas_enmascaradas=int(filas["enmascarada"].sum()),
                pares_por_estrato=pd.Series(estrato_por_par).value_counts().to_dict(), segundos=round(time.time() - t0))
    contexto = dict(calendario=calendario, habiles=habiles, pares=pares, acum_aa=acum_aa, parametros=parametros)
    return filas, info, estrato_por_par, contexto


def horizontes_a_exportar(evaluacion):
    """[(horizonte, evaluación)] de los que pasan la regla: el de 15 (los campos de siempre) y los de `horizontes` (INV-80)."""
    salida = [(ex.HORIZONTE, evaluacion)] if evaluacion.get("cumple_15", evaluacion["cumple"]) else []
    return salida + [(h, e) for h, e in sorted(evaluacion.get("horizontes", {}).items()) if e["cumple"]]


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


class Operaciones:
    def __init__(self, args):
        self.args, self.dw, self.repo = args, args.dw.resolve(), args.repo.resolve()
        self.uri = os.environ.get("MLFLOW_TRACKING_URI", ev.MLFLOW_URI_DEFECTO)
        self.cache = Path(os.environ.get("REENTRENAMIENTO_CACHE", Path.home() / ".cache" / "inventaio" / "reentrenamiento"))
        self.cache.mkdir(parents=True, exist_ok=True)
        self.inicio = datetime.now()
        self._matrices, self.info_matrices = {}, {}
        self.estrato_por_par = None

    # ── compuertas y versión ──
    def mlflow_ok(self):
        import urllib.request
        try:
            with urllib.request.urlopen(f"{self.uri}/health", timeout=10) as r:
                return r.status == 200
        except OSError:
            return False

    def version(self):
        return re_.version_datos(self.dw / "fact_ventas.csv")

    def ultima_version(self):
        if self.args.exportar_sin_regla:
            return None                            # la prueba de exportación evalúa aunque no haya datos nuevos
        mlflow = self._mlflow()
        exp = mlflow.set_experiment(EXPERIMENTO)
        runs = mlflow.search_runs([exp.experiment_id], filter_string="tags.etapa = 'corrida' and tags.estado != 'fallo' "
                                  "and tags.estado != 'sin_datos_nuevos' and tags.estado != 'prueba_exportacion'",
                                  order_by=["start_time DESC"], max_results=1)
        if runs.empty:
            return None
        fila = runs.iloc[0]
        return fila["params.version_fecha"], fila["params.version_huella"]

    # ── matriz con el catálogo vivo ──
    def matriz(self, horizonte=ex.HORIZONTE):
        """La matriz de la receta para `horizonte` (INV-80: la misma rejilla para 7, 15 y 30), una vez por corrida."""
        if horizonte in self._matrices:
            return self._matrices[horizonte]
        parametros = json.loads((self.repo / "models" / "nivel1_parametros_features.json").read_text())
        filas, info, estratos, _ = armar_matriz(self.dw, parametros, horizonte)
        filas.to_parquet(self.cache / ("matriz.parquet" if horizonte == ex.HORIZONTE else f"matriz_h{horizonte}.parquet"),
                         index=False)
        self.info_matrices[horizonte] = info
        if horizonte == ex.HORIZONTE:
            self.info_matriz, self.estrato_por_par = info, estratos
        self._matrices[horizonte] = filas
        return filas

    def horizontes_extra(self):
        """INV-80: los horizontes con paquete vigente en models/ además del de 15 (los que entraron por su evaluación)."""
        return [h for h in HORIZONTES_EXTRA if (self.repo / "models" / f"nivel1_h{h}_intermitente.joblib").is_file()]

    def _vigente(self, horizonte):
        nombre = "nivel1_intermitente.joblib" if horizonte == ex.HORIZONTE else f"nivel1_h{horizonte}_intermitente.joblib"
        return joblib.load(self.repo / "models" / nombre)

    def _especificacion(self, vigente):
        return ("lgb", features_receta(vigente["features"]))

    # ── evaluación walk-forward frente al vigente ──
    def _evaluar_horizonte(self, horizonte):
        m = self.matriz(horizonte)
        vigente = self._vigente(horizonte)
        inter = m[m["rama"] == "intermitente"].reset_index(drop=True)
        spec = self._especificacion(vigente)
        partes = []
        for desde, hasta in re_.cortes_walk_forward(inter["fecha_origen"]):
            tr, te = ex.particion(inter["fecha_origen"], inter["fin_ventana"], desde, hasta)
            modelo = expl.entrenar("candidato", spec, inter[tr & ~inter["enmascarada"].to_numpy()], vigente["hparams"],
                                   horizonte=horizonte)
            d = inter[te].copy()
            d["p50_cand"], d["pneg_cand"] = expl.predecir(modelo, d)
            d["p50_vig"], d["pneg_vig"] = hold.predecir_lote(vigente, d)
            partes.append(d)
        d = pd.concat(partes, ignore_index=True)
        d["costo_cand"], d["costo_vig"] = expl.costo(d["y"], d["pneg_cand"]), expl.costo(d["y"], d["pneg_vig"])
        regla = ex.reglas_confirmacion(ev.mejora_perdida_con_ic(d, d["costo_cand"], d["costo_vig"], B, SEMILLA),
                                       ev.mejora_con_ic(d, "y", "p50_cand", "p50_vig", B, SEMILLA), expl.coberturas(d, "pneg_cand"))
        forzado = bool(self.args.exportar_sin_regla)
        return dict(cumple=regla["cumple"] or forzado, cumple_regla=regla["cumple"], forzado=forzado, E1=regla["E1"], E2=regla["E2"], E3=regla["E3"], mejora_costo=regla["mejora_costo"],
                    costo_ic=regla["costo_ic"], mejora_wape=regla["mejora_wape"], wape_ic=regla["wape_ic"],
                    coberturas=regla["detalle_e3"].to_dict("records"), n_filas=int(len(d)), n_origenes=int(d["fecha_origen"].nunique()),
                    matriz=self.info_matrices[horizonte])

    def evaluar(self):
        """La regla de promoción del horizonte de 15 (los campos de siempre) y, INV-80, la de cada horizonte con paquete en
        `horizontes`. `cumple` si alguno pasa: se exportan solo los que pasan."""
        e15 = self._evaluar_horizonte(ex.HORIZONTE)
        extras = {h: self._evaluar_horizonte(h) for h in self.horizontes_extra()}
        return {**e15, "cumple_15": e15["cumple"], "horizontes": extras,
                "cumple": e15["cumple"] or any(e["cumple"] for e in extras.values())}

    # ── exportación de los candidatos que pasan, en una sola rama ──
    def _paquetes(self, horizonte):
        from exportar_modelos_nivel1_v2 import entrenar_baseline
        m = self.matriz(horizonte).copy()
        m[TARGET] = m["y"]
        vigente = self._vigente(horizonte)
        entrenables = m[~m["enmascarada"]]
        features = features_receta(vigente["features"])
        paquetes = {}
        inter = entrenables[entrenables["rama"] == "intermitente"]
        mod = expl.entrenar("final", ("lgb", features), inter, vigente["hparams"], horizonte=horizonte)
        paquetes["intermitente"] = {
            "tipo": "relativo", "modelo_q50": mod["m50"], "modelo_qneg": mod["mneg"], "horizonte": horizonte, "base_offset": 1.0,
            "offset_conformal_qneg": None, "hparams": vigente["hparams"], "estrato_por_par": self.estrato_por_par,
            "offset_relativo_por_estrato": mod["offsets"], "offset_relativo_global": mod["offset_global"],
            "calibracion": {"metodo": "split-CQR por estrato (INV-62)", "fraccion_calib": 0.2, "corte_fecha_origen": mod["corte_calib"],
                            "n_calib_por_estrato": mod["n_calib"]}}
        for rama in ("suave_no_perecedero", "suave_perecedero"):
            paquetes[rama] = entrenar_baseline(entrenables[entrenables["rama"] == rama], rama, self.estrato_por_par, horizonte=horizonte)
        for rama, p in paquetes.items():
            n = int((entrenables["rama"] == rama).sum())
            p.update({"rama": rama, "alpha_negocio": _alpha_negocio_de(rama), "features": features,
                      "target": TARGET if horizonte == ex.HORIZONTE else f"target_demanda_{horizonte}d", "n_filas_entrenamiento": n})
        return paquetes, features

    def _escribir(self, modelos, horizonte, evaluacion):
        """Los paquetes de `horizonte` con sus parámetros y metadatos en `modelos` (los de 15 con sus nombres de siempre)."""
        paquetes, features = self._paquetes(horizonte)
        prefijo = "nivel1" if horizonte == ex.HORIZONTE else f"nivel1_h{horizonte}"
        for rama, p in paquetes.items():
            joblib.dump(p, modelos / f"{prefijo}_{rama}.joblib")
        # el servicio exige que las features de los paquetes sean las de los parámetros (core/modelo_loader.py)
        ruta_parametros = modelos / f"{prefijo}_parametros_features.json"
        parametros = json.loads(ruta_parametros.read_text())
        if parametros["features"] != features:
            parametros["features"] = features
            ruta_parametros.write_text(json.dumps(parametros, indent=2, ensure_ascii=False) + "\n")
        ruta_metadata = modelos / f"{prefijo}_metadata.json"
        metadata = json.loads(ruta_metadata.read_text())
        metadata.update({"hu": "INV-62", "fecha_generacion": datetime.now(UTC).isoformat(), "features": features,
                         "costos": COSTOS_SUPUESTOS, "alpha_negocio": ALPHA_NEGOCIO,
                         "estratos": {"fecha_corte": evaluacion["matriz"]["corte"], "ventana_dias_habiles": 365,
                                      "cortes_volumen_acumulado": [0.5, 0.8],
                                      "pares_por_estrato": evaluacion["matriz"]["pares_por_estrato"]},
                         "entrada_datos": dict(zip(("fecha_maxima", "huella_fact_ventas"), self.version())),
                         "promocion": {k: evaluacion[k] for k in ("mejora_costo", "costo_ic", "mejora_wape", "wape_ic", "n_origenes")},
                         "nota": "Candidato del reentrenamiento programado (INV-62); se integra por PR."})
        if horizonte != ex.HORIZONTE:
            metadata["horizonte"] = horizonte
        for rama, p in paquetes.items():
            metadata.setdefault("ramas", {})[rama] = {"archivo": f"{prefijo}_{rama}.joblib", "tipo_modelo": p["tipo"],
                                                      "alpha_negocio": p["alpha_negocio"], "n_filas_entrenamiento": p["n_filas_entrenamiento"]}
        ruta_metadata.write_text(json.dumps(metadata, indent=2, ensure_ascii=False, default=str))

    def exportar(self, evaluacion):
        a_exportar = horizontes_a_exportar(evaluacion)
        fecha = self.inicio.strftime("%Y%m%d")
        rama_git = f"reentrenamiento/{'prueba-' if evaluacion.get('forzado') else ''}{fecha}-{self.inicio:%H%M}"
        destino = Path(tempfile.mkdtemp(prefix="reentrenamiento-"))
        try:
            _git(self.repo, "worktree", "add", "-b", rama_git, str(destino), self.args.base)
            modelos = destino / "models"
            for horizonte, e in a_exportar:
                self._escribir(modelos, horizonte, e)
            sumas = []
            for archivo in sorted(modelos.glob("nivel1_*")):
                sumas.append(f"{hashlib.sha256(archivo.read_bytes()).hexdigest()}  {archivo.name}")
            (modelos / "SHA256SUMS").write_text("\n".join(sumas) + "\n")
            _git(destino, "add", "models")
            detalle = "; ".join(f"{h} días: costo {e['mejora_costo']:+.1%} frente al vigente en {e['n_origenes']} orígenes"
                                for h, e in a_exportar)
            _git(destino, "-c", "user.name=ddelgadillod", "-c", "user.email=diegodelgadilloduran@gmail.com", "commit", "-q", "-m",
                 ("test(models): PRUEBA DE EXPORTACIÓN, no es un candidato: " if evaluacion.get("forzado") else "feat(models): ")
                 + f"candidato del reentrenamiento programado con datos hasta {evaluacion['matriz']['corte']}; {detalle} "
                 "walk-forward (INV-62)")
            self.paquetes_dir = modelos
            shutil.copytree(modelos, self.cache / "candidato", dirs_exist_ok=True)
        finally:
            subprocess.run(["git", "-C", str(self.repo), "worktree", "remove", "--force", str(destino)], capture_output=True)
        return rama_git

    # ── registro ──
    def _mlflow(self):
        import mlflow
        mlflow.set_tracking_uri(self.uri)
        return mlflow

    def registrar(self, estado, info):
        mlflow = self._mlflow()
        mlflow.set_experiment(EXPERIMENTO)
        version = info.get("version", ("", ""))
        e = info.get("evaluacion")
        if e and e.get("forzado") and not e.get("cumple_regla"):
            estado = "prueba_exportacion"          # exportada solo para verificar el proceso: no es un candidato
        with mlflow.start_run(run_name=f"corrida_{self.inicio:%Y%m%d-%H%M}") as run:
            mlflow.set_tags({"hu": "INV-62", "etapa": "corrida", "estado": estado, "commit": hold.commit_actual(),
                             **({"rama_candidato": info["rama"]} if info.get("rama") else {}),
                             **({"error": info["error"][:500]} if info.get("error") else {})})
            mlflow.log_params({"version_fecha": version[0], "version_huella": version[1], "dw": str(self.dw),
                               "receta": "LightGBM relativo, 14 features" + (f" + {', '.join(FEATURES_EXTRA)}" if FEATURES_EXTRA else "")
                               + ", máscara de censura"})
            if e:
                mlflow.log_metrics({"mejora_costo": e["mejora_costo"], "costo_ic_bajo": e["costo_ic"][0], "costo_ic_alto": e["costo_ic"][1],
                                    "mejora_wape": e["mejora_wape"], "wape_ic_alto": e["wape_ic"][1], "E1": float(e["E1"]),
                                    "E2": float(e["E2"]), "E3": float(e["E3"]), "n_origenes": e["n_origenes"], "n_filas": e["n_filas"]})
                for c in e["coberturas"]:
                    mlflow.log_metric(f"cobertura_{c['estrato'] or 'rama'}", float(c["cobertura"]))
                # INV-80: la regla de cada horizonte con paquete, con su prefijo (h7_, h30_)
                for h, eh in e.get("horizontes", {}).items():
                    mlflow.log_metrics({f"h{h}_mejora_costo": eh["mejora_costo"], f"h{h}_costo_ic_bajo": eh["costo_ic"][0],
                                        f"h{h}_mejora_wape": eh["mejora_wape"], f"h{h}_E1": float(eh["E1"]),
                                        f"h{h}_E2": float(eh["E2"]), f"h{h}_E3": float(eh["E3"]), f"h{h}_cumple": float(eh["cumple"])})
                ruta = self.cache / "evaluacion.json"
                ruta.write_text(json.dumps(hold.a_json(e), ensure_ascii=False, indent=2))
                mlflow.log_artifact(str(ruta))
            if getattr(self, "paquetes_dir", None):
                mlflow.log_artifact(str(self.cache / "candidato" / "nivel1_metadata.json"), artifact_path="candidato")
                mlflow.log_artifact(str(self.cache / "candidato" / "SHA256SUMS"), artifact_path="candidato")
            return run.info.run_id


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dw", type=Path, required=True, help="DW en CSV (salida del ETL) con los datos al día")
    ap.add_argument("--repo", type=Path, required=True, help="repositorio con los modelos vigentes en models/")
    ap.add_argument("--base", default="develop", help="rama desde la que se crea la rama del candidato")
    ap.add_argument("--exportar-sin-regla", action="store_true",
                    help="solo para verificar el proceso: exporta el candidato aunque no cumpla la regla (rama reentrenamiento/prueba-…, "
                         "estado prueba_exportacion); nunca desde el temporizador")
    args = ap.parse_args()
    t0 = time.time()
    try:
        salida = re_.orquestar(Operaciones(args))
    except re_.MlflowNoResponde as e:
        print(f"FALLA: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 -- la falla queda registrada en MLflow por orquestar y en el journal
        print(f"FALLA: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    resumen = {k: v for k, v in salida.items() if k != "evaluacion"}
    if salida.get("evaluacion", {}).get("forzado") and not salida["evaluacion"].get("cumple_regla"):
        resumen["estado"] = "prueba_exportacion"
    if "evaluacion" in salida:
        e = salida["evaluacion"]
        resumen["regla"] = (f"costo {e['mejora_costo']:+.2%} [{e['costo_ic'][0]:+.2%}; {e['costo_ic'][1]:+.2%}], "
                            f"WAPE {e['mejora_wape']:+.2%}, criterios {e['E1']}/{e['E2']}/{e['E3']}")
        for h, eh in e.get("horizontes", {}).items():
            resumen[f"regla_{h}_dias"] = (f"{'pasa' if eh['cumple'] else 'no pasa'}: costo {eh['mejora_costo']:+.2%}, "
                                          f"WAPE {eh['mejora_wape']:+.2%}")
    print(f"corrida terminada en {time.time() - t0:.0f} s: {resumen}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
