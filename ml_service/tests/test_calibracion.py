"""
INV-73 — Monitoreo de la calibración del pronóstico (prediccion/calibracion.py).

Casos de la ficha (dentro, fuera, pocas filas), el semáforo, el mes y los orígenes, la reconstrucción frente al camino
del servicio par a par, las versiones de los datos y del modelo, y la corrida mensual con un MLflow en memoria (el CI no
instala MLflow).
"""
import json
import types

import pandas as pd
import pytest

from prediccion import calibracion as cal
from prediccion.features import Calendario
from prediccion.servicio import pronosticar_par
from tests.conftest import BodegaFalsa, marcas_calendario


def filas_de(rama, estrato, n, cubiertas, objetivo=0.893):
    return pd.DataFrame({"rama": rama, "estrato": estrato, "objetivo": objetivo,
                         "cubre": [True] * cubiertas + [False] * (n - cubiertas)})


# ── Regla ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cobertura, objetivo, filas, esperado", [
    (0.90, 0.893, 300, "dentro"),            # ficha: dentro de tolerancia
    (0.82, 0.893, 300, "fuera"),             # ficha: fuera de tolerancia
    (0.70, 0.893, 50, "insuficiente"),       # ficha: pocas filas
    (0.853, 0.893, 300, "limite"),           # desvío 0,04
    (0.843, 0.893, 300, "limite"),           # desvío 0,05 justo: todavía en tolerancia
    (0.923, 0.893, 300, "dentro"),           # desvío 0,03 justo, por arriba
    (0.25, 0.167, 200, "fuera"),             # 200 filas ya deciden
])
def test_estado_grupo(cobertura, objetivo, filas, esperado):
    assert cal.estado_grupo(cobertura, objetivo, filas) == esperado


def test_coberturas_por_rama_y_estrato():
    filas = pd.concat([filas_de("intermitente", "cabeza", 300, 246),       # 0,82: fuera
                       filas_de("intermitente", "cola", 300, 270),         # 0,90: dentro
                       filas_de("intermitente", None, 10, 10),             # sin estrato: solo en la rama
                       filas_de("suave_perecedero", "medio", 50, 35, objetivo=0.167)])
    grupos = cal.coberturas(filas)
    assert [(g["rama"], g["estrato"]) for g in grupos] == [
        ("intermitente", None), ("intermitente", "cabeza"), ("intermitente", "cola"),
        ("suave_perecedero", None), ("suave_perecedero", "medio")]
    rama = grupos[0]
    assert rama["filas"] == 610 and rama["cobertura"] == round(526 / 610, 4)
    assert grupos[1]["estado"] == "fuera" and grupos[1]["desvio"] == round(0.82 - 0.893, 4)
    assert grupos[4]["estado"] == "insuficiente" and grupos[4]["objetivo"] == 0.167


def test_coberturas_estrato_desconocido_va_al_final():
    filas = pd.concat([filas_de("intermitente", "otro", 10, 9), filas_de("intermitente", "cabeza", 10, 9)])
    assert [g["estrato"] for g in cal.coberturas(filas)] == [None, "cabeza", "otro"]


def test_evaluar_fuera_con_acciones_por_rama():
    grupos = cal.coberturas(pd.concat([filas_de("intermitente", "cabeza", 300, 246),
                                       filas_de("intermitente", "cola", 300, 270),
                                       filas_de("suave_no_perecedero", "cabeza", 300, 297)]))   # 0,99: fuera por arriba
    resumen = cal.evaluar(grupos)
    assert resumen["estado"] == "fuera"
    assert resumen["fuera"] == 3                    # cabeza intermitente, y la rama y la cabeza de la suave
    assert [a["rama"] for a in resumen["acciones"]] == ["intermitente", "suave_no_perecedero"]
    assert "ajuste por estrato" in resumen["acciones"][0]["accion"]
    assert "razones" in resumen["acciones"][1]["accion"]
    assert "sin tocar el modelo" in resumen["acciones"][1]["accion"]
    assert resumen["desvio_maximo"] == round(0.99 - 0.893, 4)


def test_evaluar_sin_aviso_y_solo_insuficientes():
    limite = cal.evaluar(cal.coberturas(filas_de("intermitente", "cola", 300, 256)))    # 0,853
    assert (limite["estado"], limite["fuera"], limite["acciones"]) == ("limite", 0, [])
    pocas = cal.evaluar(cal.coberturas(filas_de("intermitente", "cola", 50, 35)))
    assert (pocas["estado"], pocas["desvio_maximo"]) == ("insuficiente", None)
    assert cal.evaluar([])["estado"] == "insuficiente"


# ── Mes y orígenes ────────────────────────────────────────────────────────

def calendario(hasta, marcas_hasta="2026-12-31"):
    habiles = pd.date_range("2026-07-01", hasta, freq="B")
    return Calendario(habiles=habiles, marcas=marcas_calendario(pd.date_range("2026-07-01", marcas_hasta, freq="D")))


def test_mes_evaluado_completo_e_incompleto():
    assert cal.mes_evaluado(calendario("2026-09-30")) == pd.Period("2026-09", "M")
    assert cal.mes_evaluado(calendario("2026-09-18")) == pd.Period("2026-08", "M")


def test_mes_evaluado_sin_dim_tiempo_despues_del_ultimo_dato():
    assert cal.mes_evaluado(calendario("2026-09-30", marcas_hasta="2026-09-30")) == pd.Period("2026-09", "M")
    assert cal.mes_evaluado(calendario("2026-09-29", marcas_hasta="2026-09-29")) == pd.Period("2026-08", "M")


def test_origenes_del_mes_cuya_ventana_termina_en_el_mes():
    habiles = calendario("2026-09-30").habiles
    mes = pd.Period("2026-09", "M")
    todos = cal.origenes_del_mes(habiles, mes, paso=1)
    fines = [habiles[habiles.get_loc(o) + cal.HORIZONTE] for o in todos]
    assert all(f.to_period("M") == mes for f in fines)
    assert len(todos) == 22                          # los 22 días hábiles (lunes a viernes) de septiembre de 2026
    anterior = habiles[habiles.get_loc(todos[0]) - 1]
    assert habiles[habiles.get_loc(anterior) + cal.HORIZONTE].to_period("M") != mes
    cada5 = cal.origenes_del_mes(habiles, mes)
    assert cada5[-1] == todos[-1] and list(cada5) == list(todos[::-1][::5][::-1])


# ── Reconstrucción y cálculo ──────────────────────────────────────────────

@pytest.fixture()
def bodega():
    b = BodegaFalsa()
    for codigo in ("P1", "P2", "P3"):
        b.agregar_stock(codigo, "PRINCIPAL", 10)
    return b


def test_reconstruir_igual_al_servicio_par_a_par(bodega, modelo_loader):
    datos = cal.cargar_datos(bodega)
    assert datos.sucursales == ["PRINCIPAL", "LA 21", "GLORIETA"]
    origenes = cal.origenes_del_mes(datos.calendario.habiles, cal.mes_evaluado(datos.calendario))
    filas, sin_historia = cal.reconstruir(datos, modelo_loader, origenes)
    assert len(filas) == 2 * len(origenes)           # P1 y P2 en cada origen; P3 empieza después de todos
    assert sin_historia == 0
    habiles = datos.calendario.habiles
    for k, origen in enumerate(origenes):
        i = habiles.get_loc(origen)
        for j, codigo in enumerate(("P1", "P2")):
            serie = datos.ventas[(codigo, "PRINCIPAL")]
            esperado = pronosticar_par(modelo_loader, datos.catalogo[codigo], "PRINCIPAL",
                                       serie[serie.index <= origen], datos.calendario, origen)
            fila = filas.iloc[2 * k + j]
            assert fila["rama"] == esperado.rama
            assert fila["limite"] == pytest.approx(esperado.limite_superior, abs=1e-9)
            assert fila["vendido"] == pytest.approx(serie.reindex(habiles[i + 1:i + 16], fill_value=0).sum())
            assert fila["cubre"] == (fila["vendido"] <= fila["limite"])


def test_reconstruir_cuenta_los_pares_sin_historia(bodega, modelo_loader):
    datos = cal.cargar_datos(bodega)
    habiles = datos.calendario.habiles
    origen = habiles[habiles.get_loc(pd.Timestamp("2025-01-20"))]     # P1 y P2 aún no tienen 30 días hábiles
    filas, sin_historia = cal.reconstruir(datos, modelo_loader, pd.DatetimeIndex([origen]))
    assert filas.empty and sin_historia == 2


def test_calcular_sin_datos_del_negocio_y_simulada(bodega, modelo_loader):
    datos = cal.cargar_datos(bodega)
    real = cal.calcular(datos, modelo_loader)
    assert real["mes_evaluado"] == "2025-06" and real["fuente"] == "reconstruidas"
    assert real["origenes"]["hasta"] == "2025-06-15" and real["simulada"] is None
    assert real["estado"] == "insuficiente"         # pocas filas: no decide
    texto = json.dumps(real, ensure_ascii=False)
    assert "P1" not in texto and "PRINCIPAL" not in texto and "PRODUCTO" not in texto
    simulada = cal.calcular(datos, modelo_loader, factor_ventas=50.0)
    assert simulada["simulada"] == 50.0
    assert simulada["grupos"][0]["cobertura"] < real["grupos"][0]["cobertura"]


def test_calcular_sin_origenes_o_sin_historia(modelo_loader):
    vacia = BodegaFalsa()
    vacia._calendario = Calendario(habiles=vacia._calendario.habiles[:10], marcas=vacia._calendario.marcas)
    with pytest.raises(LookupError, match="orígenes"):
        cal.calcular(cal.cargar_datos(vacia), modelo_loader)
    sin_stock = cal.cargar_datos(BodegaFalsa())        # la foto vacía: no hay pares servidos
    assert sin_stock.catalogo == {} and sin_stock.ventas == {}
    corta = BodegaFalsa()
    corta.agregar_stock("P3", "PRINCIPAL", 1)
    corta._ventas[("P3", "PRINCIPAL")] = pd.Series(1.0, index=corta._calendario.habiles[:40:20])
    with pytest.raises(LookupError, match="historia"):
        cal.calcular(cal.cargar_datos(corta), modelo_loader)


def test_versiones(bodega, tmp_path):
    datos = cal.cargar_datos(bodega)
    version = cal.version_datos(datos)
    assert version["fecha"] == "2025-06-30" and len(version["huella"]) == 12
    assert cal.version_datos(cal.cargar_datos(bodega)) == version
    bodega._ventas[("P1", "PRINCIPAL")].iloc[-1] += 1
    assert cal.version_datos(cal.cargar_datos(bodega))["huella"] != version["huella"]

    (tmp_path / "nivel1_intermitente.joblib").write_bytes(b"a")
    sin_sumas = cal.version_modelo(tmp_path)
    (tmp_path / "SHA256SUMS").write_text("x  nivel1_intermitente.joblib\n")
    con_sumas = cal.version_modelo(tmp_path)
    assert len(con_sumas) == 12 and con_sumas != sin_sumas


# ── Corrida mensual con MLflow ────────────────────────────────────────────

class MLflowFalso:
    """Lo que usa la corrida de la API de MLflow, en memoria."""

    def __init__(self):
        self.runs, self.experimentos = [], {}
        self.artifacts = types.SimpleNamespace(load_dict=self._load_dict)

    def get_experiment_by_name(self, nombre):
        return self.experimentos.get(nombre)

    def set_experiment(self, nombre):
        self.experimentos.setdefault(nombre, types.SimpleNamespace(experiment_id=str(len(self.experimentos) + 1)))

    def search_runs(self, experiment_ids, filter_string, max_results, order_by, output_format):
        condiciones = dict(c.replace("tags.", "").split(" = ") for c in filter_string.split(" and "))
        hallados = [r for r in reversed(self.runs)
                    if all(f"'{r['tags'].get(k)}'" == v for k, v in condiciones.items())]
        return [types.SimpleNamespace(info=types.SimpleNamespace(run_id=r["id"])) for r in hallados[:max_results]]

    def start_run(self, run_name):
        run = {"id": f"run{len(self.runs) + 1}", "nombre": run_name, "tags": {}, "params": {}, "metricas": {}}
        self.runs.append(run)
        falso = self

        class Contexto:
            def __enter__(self):
                return types.SimpleNamespace(info=types.SimpleNamespace(run_id=run["id"]))

            def __exit__(self, *exc):
                falso._actual = None

        self._actual = run
        return Contexto()

    def set_tags(self, tags):
        self._actual["tags"].update(tags)

    def log_params(self, params):
        self._actual["params"].update(params)

    def log_metrics(self, metricas):
        self._actual["metricas"].update(metricas)

    def log_dict(self, contenido, nombre):
        self._actual["artefactos"] = {nombre: json.loads(json.dumps(contenido))}

    def _load_dict(self, uri):
        run_id, nombre = uri.removeprefix("runs:/").split("/", 1)
        return next(r for r in self.runs if r["id"] == run_id)["artefactos"][nombre]


def test_corrida_registra_y_no_repite(bodega, modelo_loader, tmp_path, capsys):
    mlflow = MLflowFalso()
    salida = tmp_path / "calibracion.json"
    primero = cal.correr(bodega, modelo_loader, mlflow, salida)
    assert primero["reutilizado"] is False and primero["run_id"] == "run1"
    run = mlflow.runs[0]
    assert run["tags"]["version_datos"] == primero["version_datos"]["huella"]
    assert run["tags"]["simulada"] == "no" and run["tags"]["acciones"] == "ninguna"
    assert run["params"]["origenes"] == primero["origenes"]["n"]
    assert "cobertura_intermitente" in run["metricas"] and "desvio_maximo" not in run["metricas"]
    assert json.loads(salida.read_text())["run_id"] == "run1"

    segundo = cal.correr(bodega, modelo_loader, mlflow, salida)
    assert segundo["reutilizado"] is True and segundo["run_id"] == "run1" and len(mlflow.runs) == 1
    assert "sin datos nuevos" in capsys.readouterr().out

    cal.correr(bodega, modelo_loader, mlflow, salida, forzar=True)
    simulada = cal.correr(bodega, modelo_loader, mlflow, salida, factor_ventas=50.0)
    assert len(mlflow.runs) == 3 and mlflow.runs[2]["tags"]["simulada"] == "50.0"
    assert mlflow.runs[2]["nombre"].endswith("_simulada_50.0") and simulada["reutilizado"] is False

    bodega._ventas[("P2", "PRINCIPAL")].iloc[-1] += 1        # datos nuevos: vuelve a calcular
    assert cal.correr(bodega, modelo_loader, mlflow, salida)["run_id"] == "run4"


def test_registrar_aviso_con_acciones(modelo_loader):
    mlflow = MLflowFalso()
    grupos = cal.coberturas(pd.concat([filas_de("intermitente", "cabeza", 300, 246), filas_de("intermitente", "cola", 300, 270)]))
    resultado = {"mes_evaluado": "2026-09", "fuente": "reconstruidas", "simulada": None, "fecha_datos": "2026-09-30",
                 "fecha_inventario": "2026-09-30", "origenes": {"n": 6, "desde": "2026-08-21", "hasta": "2026-09-15"},
                 "version_datos": {"huella": "abc"}, "version_modelo": "def", "filas": 600, "segundos": 1.0,
                 "grupos": grupos, **cal.evaluar(grupos)}
    cal.registrar(mlflow, resultado)
    run = mlflow.runs[0]
    assert run["tags"]["estado"] == "fuera" and run["tags"]["acciones"].startswith("intermitente: reestimar")
    assert run["metricas"]["fuera"] == 1 and run["metricas"]["cobertura_intermitente_cabeza"] == 0.82
    assert run["metricas"]["desvio_maximo"] == 0.073


def test_main_sin_mlflow_y_factor_invalido(capsys):
    assert cal.main(["--mlflow", "http://127.0.0.1:9"]) == 2
    assert "MLflow no responde" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cal.main(["--simular-descalibracion", "0"])


def test_main_completo(monkeypatch, bodega, modelo_loader, tmp_path):
    """El camino de main con la bodega y MLflow reemplazados: arma la bodega con la URL y escribe la salida."""
    import sys

    import prediccion.bodega as modulo_bodega

    mlflow = MLflowFalso()
    mlflow.set_tracking_uri = lambda uri: None
    monkeypatch.setitem(sys.modules, "mlflow", mlflow)
    monkeypatch.setattr(cal, "mlflow_responde", lambda uri: True)
    monkeypatch.setattr(modulo_bodega, "BodegaPostgres", lambda engine: bodega)
    salida = tmp_path / "c.json"
    assert cal.main(["--bd", "sqlite://", "--modelos", str(modelo_loader.modelos_dir), "--salida", str(salida)]) == 0
    assert json.loads(salida.read_text())["estado"] == "insuficiente"
    monkeypatch.setattr(modulo_bodega, "BodegaPostgres", lambda engine: BodegaFalsa())      # sin pares servidos
    assert cal.main(["--bd", "sqlite://", "--modelos", str(modelo_loader.modelos_dir), "--salida", str(salida),
                     "--forzar"]) == 1


def test_mlflow_responde_sin_servidor():
    assert cal.mlflow_responde("http://127.0.0.1:9/") is False



@pytest.mark.bodega
def test_calculo_con_la_bodega_real(bodega_real, modelo_loader):
    """Con la bodega real (en local, la pila de pruebas): el mes completo, los orígenes de la rejilla y los grupos de las
    ramas del modelo, con la regla aplicada en cada uno."""
    datos = cal.cargar_datos(bodega_real)
    resultado = cal.calcular(datos, modelo_loader)
    mes = pd.Period(resultado["mes_evaluado"], "M")
    assert mes == cal.mes_evaluado(datos.calendario) and mes <= datos.calendario.ultima_fecha.to_period("M")
    assert resultado["origenes"]["n"] >= 1 and resultado["filas"] > 0
    assert {g["rama"] for g in resultado["grupos"]} <= set(cal.RAMAS)
    for grupo in resultado["grupos"]:
        assert grupo["estado"] in cal.ESTADOS
        assert (grupo["estado"] == "insuficiente") == (grupo["filas"] < cal.MINIMO_FILAS)
    assert resultado["estado"] == cal.evaluar(resultado["grupos"])["estado"]


# ── Predicciones guardadas ────────────────────────────────────────────────

def lote(desde, hasta, codigos=("P1", "P2"), sucursal="PRINCIPAL", limite=1e9):
    return pd.DataFrame({"codigo_item": list(codigos), "sucursal": sucursal, "rama": "intermitente", "estrato": "cola",
                         "q50": 1.0, "limite": limite, "objetivo": 0.893,
                         "ventana_desde": pd.Timestamp(desde), "ventana_hasta": pd.Timestamp(hasta)})


def test_comparar_guardadas_solo_las_ventanas_del_mes_ya_vendidas(bodega):
    datos = cal.cargar_datos(bodega)
    mes = pd.Period("2025-06", "M")
    guardadas = pd.concat([lote("2025-06-02", "2025-06-16", ("P1", "P2", "PX")),     # PX ya no está en la foto
                           lote("2025-06-02", "2025-06-16", ("P1",)),                 # el mismo par y ventana: una vez
                           lote("2025-06-02", "2025-06-16", ("P1",), sucursal="LA 21"),   # sin ventas: 0
                           lote("2025-06-20", "2025-07-04", ("P1",)),                 # termina después del último dato
                           lote("2025-05-01", "2025-05-15", ("P1",))], ignore_index=True)   # de otro mes
    tabla = cal.comparar_guardadas(guardadas, datos, mes)
    assert list(tabla.columns) == ["rama", "estrato", "objetivo", "limite", "vendido", "cubre"]
    assert len(tabla) == 3
    p1 = datos.ventas[("P1", "PRINCIPAL")]
    p2 = datos.ventas[("P2", "PRINCIPAL")]
    assert sorted(tabla["vendido"]) == sorted([0.0, p1["2025-06-02":"2025-06-16"].sum(),
                                               p2["2025-06-02":"2025-06-16"].sum()])
    assert tabla["cubre"].all()
    assert cal.comparar_guardadas(None, datos, mes).empty
    assert cal.comparar_guardadas(guardadas, datos, mes, factor_ventas=2.0)["vendido"].sum() == \
        pytest.approx(2 * tabla["vendido"].sum())


def test_calcular_decide_con_las_guardadas(bodega, modelo_loader):
    datos = cal.cargar_datos(bodega)
    resultado = cal.calcular(datos, modelo_loader, guardadas=lote("2025-06-02", "2025-06-16", limite=0.0))
    assert resultado["fuente"] == "guardadas" and resultado["filas"] == 2
    assert resultado["grupos"][0]["cobertura"] == 0.0                # límite 0: no cubre lo vendido
    assert resultado["reconstruidas"]["filas"] > 0 and resultado["reconstruidas"]["estado"] == "insuficiente"
    sin_comparables = cal.calcular(datos, modelo_loader, guardadas=lote("2025-07-01", "2025-07-15"))
    assert sin_comparables["fuente"] == "reconstruidas" and "reconstruidas" not in sin_comparables


def test_corrida_con_lotes_guardados(bodega, modelo_loader, tmp_path):
    from prediccion.lote_servido import a_csv_gz

    carpeta = tmp_path / "predicciones"
    carpeta.mkdir()
    assert cal.leer_guardadas(carpeta).empty and cal.huella_guardadas(None) == "ninguna"
    mlflow, salida = MLflowFalso(), tmp_path / "c.json"
    primero = cal.correr(bodega, modelo_loader, mlflow, salida, guardadas_dir=carpeta)
    assert primero["fuente"] == "reconstruidas" and mlflow.runs[0]["tags"]["guardadas"] == "ninguna"

    (carpeta / "2025-06-01.csv.gz").write_bytes(a_csv_gz(lote("2025-06-02", "2025-06-16")))
    segundo = cal.correr(bodega, modelo_loader, mlflow, salida, guardadas_dir=carpeta)
    assert segundo["reutilizado"] is False and segundo["fuente"] == "guardadas"
    run = mlflow.runs[1]
    assert run["tags"]["guardadas"] == cal.huella_guardadas(carpeta) != "ninguna"
    assert run["tags"]["reconstruidas_estado"] == "insuficiente" and "reconstruidas_fuera" in run["metricas"]
    assert cal.correr(bodega, modelo_loader, mlflow, salida, guardadas_dir=carpeta)["reutilizado"] is True
