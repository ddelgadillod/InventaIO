"""
InventAI/o — ML Service: monitoreo de la calibración del pronóstico (INV-73, docs/INV-73-requerimientos.md).

Mide si el límite de negocio sigue cubriendo lo vendido en la proporción que busca cada rama: la cobertura (fracción de
filas en las que lo vendido en la ventana quedó en o por debajo del límite), por rama y por estrato de volumen, frente al
objetivo de negocio del paquete (0,893 en las ramas no perecederas y 0,167 en la perecedera). La regla es la del
preregistro del holdout de INV-63 (notebooks/holdout_2026.py): desvío de hasta 0,05 en cada rama y en cada estrato con
200 filas o más; con menos filas, el grupo es «insuficiente» y no decide. El semáforo agrega «en el límite» entre 0,03
y 0,05.

- Mes evaluado: el último mes calendario con las ventas completas.
- Orígenes: los días hábiles cuya ventana de 15 días hábiles termina dentro del mes evaluado, uno cada 5.
- Predicciones reconstruidas: las que habría servido el motor vigente en cada origen, con el mismo camino del servicio
  (`servicio.pronosticar_lote`, con las features calculadas con los datos hasta el origen), sobre los pares que sirve hoy:
  los productos de la última foto de inventario en las sucursales físicas.

El resultado no lleva códigos de producto, nombres ni sucursales: solo ramas, estratos, filas, coberturas y fechas.

Comando mensual (lo corre la máquina de tareas; en local, a mano). Registra la corrida en MLflow y no repite si la
versión de los datos y la del modelo ya se evaluaron:

    python -m prediccion.calibracion --bd URL --salida calibracion.json [--mlflow URI] [--simular-descalibracion 1.3]
"""
import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from core.modelo_loader import RAMAS
from prediccion.features import (
    Calendario,
    CalendarioInsuficiente,
    HistoriaInsuficiente,
    factor_calendario,
)
from prediccion.servicio import pronosticar_lote
from transferencias.motor import TIPOS_SUCURSAL_FISICA

HORIZONTE = 15              # días hábiles de la ventana del modelo
# Un origen cada 5 días hábiles: con todos (30 en septiembre de 2026) el cálculo tardó 194 s en local, más de los 120 s
# que fijaron los requerimientos para pasar a esta rejilla (medición del 12-dic)
PASO_ORIGENES = 5
TOLERANCIA = 0.05           # desvío máximo de la regla del preregistro (|cobertura - objetivo|)
LIMITE = 0.03               # con un desvío mayor, y hasta la tolerancia, el grupo queda «en el límite»
MINIMO_FILAS = 200          # con menos filas el grupo es «insuficiente» y no activa avisos
ESTRATOS = ("cabeza", "medio", "cola")
ESTADOS = ("insuficiente", "dentro", "limite", "fuera")      # de menor a mayor gravedad
EXPERIMENTO = "INV-73-calibracion-pronostico"
ACCIONES = {
    "intermitente": "reestimar el ajuste por estrato (los offsets de la calibración), sin tocar el modelo",
    "suave_no_perecedero": "reestimar las razones del cuantil por estrato, sin tocar el modelo",
    "suave_perecedero": "reestimar las razones del cuantil por estrato, sin tocar el modelo",
}
MLFLOW_DEFECTO = "http://127.0.0.1:5000"


# ── Mes y orígenes ────────────────────────────────────────────────────────

def mes_evaluado(calendario: Calendario) -> pd.Period:
    """El mes del último dato si sus ventas están completas (el siguiente día hábil ya es de otro mes); si no, el
    anterior. Sin dim_tiempo después del último dato, el mes cuenta como completo solo si el último dato es fin de mes."""
    ultima = calendario.ultima_fecha
    mes = ultima.to_period("M")
    try:
        completo = calendario.proximos_habiles(ultima, 1)[0].to_period("M") != mes
    except CalendarioInsuficiente:
        completo = ultima.is_month_end
    return mes if completo else mes - 1


def origenes_del_mes(habiles, mes: pd.Period, horizonte: int = HORIZONTE, paso: int = PASO_ORIGENES) -> pd.DatetimeIndex:
    """Los días hábiles cuya ventana (los `horizonte` días hábiles siguientes) termina dentro de `mes`, uno cada `paso`,
    contados hacia atrás desde el más reciente (que siempre entra)."""
    habiles = pd.DatetimeIndex(habiles)
    fines = habiles[horizonte:]                    # la ventana del origen i termina en habiles[i + horizonte]
    todos = habiles[:len(fines)][fines.to_period("M") == mes]
    return todos[::-1][::paso][::-1]


# ── Regla ─────────────────────────────────────────────────────────────────

def estado_grupo(cobertura: float, objetivo: float, filas: int) -> str:
    """'insuficiente' con menos de MINIMO_FILAS; si no, 'dentro', 'limite' o 'fuera' según el desvío."""
    if filas < MINIMO_FILAS:
        return "insuficiente"
    desvio = round(abs(cobertura - objetivo), 9)          # sin el ruido de la resta en coma flotante
    if desvio <= LIMITE:
        return "dentro"
    return "limite" if desvio <= TOLERANCIA else "fuera"


def _grupo(rama: str, estrato: str | None, g: pd.DataFrame, objetivo: float) -> dict:
    cobertura = float(g["cubre"].mean())
    return {"rama": rama, "estrato": estrato, "filas": int(len(g)), "cobertura": round(cobertura, 4),
            "objetivo": objetivo, "desvio": round(cobertura - objetivo, 4),
            "estado": estado_grupo(cobertura, objetivo, len(g))}


def coberturas(filas: pd.DataFrame) -> list:
    """Un grupo por rama (todas sus filas) y uno por cada estrato de la rama. `filas`: columnas rama, estrato (None si
    el par no tiene estrato: cuenta en la rama y no en un estrato), objetivo y cubre."""
    grupos = []
    for rama in [r for r in RAMAS if r in set(filas["rama"])]:
        g = filas[filas["rama"] == rama]
        objetivo = float(g["objetivo"].iloc[0])
        grupos.append(_grupo(rama, None, g, objetivo))
        presentes = set(g["estrato"].dropna())
        for estrato in [e for e in ESTRATOS if e in presentes] + sorted(presentes - set(ESTRATOS)):
            grupos.append(_grupo(rama, estrato, g[g["estrato"] == estrato], objetivo))
    return grupos


def evaluar(grupos: list) -> dict:
    """Estado global (el más grave de los grupos), cuántos grupos están fuera, el mayor desvío de los evaluables y la
    acción registrada de cada rama con algún grupo fuera."""
    evaluables = [g for g in grupos if g["estado"] != "insuficiente"]
    fuera = [g for g in grupos if g["estado"] == "fuera"]
    return {
        "estado": max((g["estado"] for g in grupos), key=ESTADOS.index, default="insuficiente"),
        "fuera": len(fuera),
        "desvio_maximo": max((abs(g["desvio"]) for g in evaluables), default=None),
        "acciones": [{"rama": rama, "accion": ACCIONES[rama]} for rama in dict.fromkeys(g["rama"] for g in fuera)],
    }


# ── Datos y reconstrucción ────────────────────────────────────────────────

@dataclass(frozen=True)
class Datos:
    """Lo que el cálculo lee de la bodega: el calendario, la foto, los productos y las series de los pares servidos."""
    calendario: Calendario
    fecha_inventario: pd.Timestamp
    catalogo: dict
    sucursales: list
    ventas: dict


def cargar_datos(bodega) -> Datos:
    """Los pares que sirve hoy el servicio (los productos de la última foto en las sucursales físicas, como la
    recomendación de transferencias) con su venta diaria hasta el último dato."""
    calendario = bodega.calendario()
    fecha_inventario = bodega.fecha_inventario()
    codigos = sorted({fila["codigo_item"] for fila in bodega.inventario(fecha_inventario)})
    catalogo = bodega.productos(codigos) if codigos else {}
    sucursales = [s["nombre"] for s in bodega.sucursales() if s["tipo"] in TIPOS_SUCURSAL_FISICA]
    ventas = bodega.ventas_diarias_lote(sorted(catalogo), sucursales, hasta=calendario.ultima_fecha)
    return Datos(calendario, fecha_inventario, catalogo, sucursales, ventas)


def version_datos(datos: Datos) -> dict:
    """Fecha del último dato y huella de las series que usa el cálculo: cambia si cambia una venta de un par servido."""
    h = hashlib.sha256(f"{datos.calendario.ultima_fecha.date()}|{datos.fecha_inventario.date()}".encode())
    for par in sorted(datos.ventas):
        serie = datos.ventas[par]
        h.update(f"|{par[0]}|{par[1]}|{len(serie)}|{float(serie.sum()):.4f}".encode())
    return {"fecha": datos.calendario.ultima_fecha.date().isoformat(), "huella": h.hexdigest()[:12]}


def version_modelo(modelos_dir) -> str:
    """Huella de SHA256SUMS de models/ (las sumas de los paquetes y sus metadatos); sin ese archivo, la de los paquetes."""
    modelos_dir = Path(modelos_dir)
    sumas = modelos_dir / "SHA256SUMS"
    archivos = [sumas] if sumas.is_file() else sorted(modelos_dir.glob("nivel1_*"))
    h = hashlib.sha256()
    for archivo in archivos:
        h.update(archivo.read_bytes())
    return h.hexdigest()[:12]


def reconstruir(datos: Datos, modelo_loader, origenes, factor_ventas: float = 1.0,
                horizonte: int = HORIZONTE) -> tuple:
    """Las filas (rama, estrato, objetivo, límite, vendido y si lo cubre) de cada par servido en cada origen, con el
    pronóstico que habría servido el motor en esa fecha. `factor_ventas` multiplica lo vendido (descalibración
    simulada). Devuelve (filas, pares sin historia suficiente en algún origen, contados por origen)."""
    habiles = datos.calendario.habiles
    parametros = modelo_loader.parametros_features
    pares = [(c, s) for c in sorted(datos.catalogo) for s in datos.sucursales
             if (c, s) in datos.ventas and not datos.ventas[(c, s)].empty]
    inicios = np.array([datos.ventas[par].index[0] for par in pares], dtype="datetime64[ns]")
    estrato_por_par = modelo_loader.get("intermitente").get("estrato_por_par", {})

    # Lo vendido por par en los días hábiles que cubren todas las ventanas, para sumar cada ventana por columnas
    i0 = habiles.get_loc(origenes[0])
    dias = habiles[i0 + 1:habiles.get_loc(origenes[-1]) + horizonte + 1]
    vendido = np.zeros((len(pares), len(dias)))
    for k, par in enumerate(pares):
        serie = datos.ventas[par]
        posiciones = dias.get_indexer(serie.index)
        en_rango = posiciones >= 0
        vendido[k, posiciones[en_rango]] = serie.to_numpy(dtype=float)[en_rango]

    partes, sin_historia = [], 0
    for origen in origenes:
        i = habiles.get_loc(origen)
        candidatos = np.flatnonzero(inicios <= np.datetime64(origen))
        solicitudes = [(datos.catalogo[pares[k][0]], pares[k][1], datos.ventas[pares[k]]) for k in candidatos]
        resultados = pronosticar_lote(modelo_loader, solicitudes, datos.calendario, origen,
                                      factor_calendario_ventana=factor_calendario(datos.calendario, origen, parametros))
        y = vendido[candidatos, i - i0:i - i0 + horizonte].sum(axis=1) * factor_ventas
        filas = []
        for k, valor, resultado in zip(candidatos, y, resultados):
            if isinstance(resultado, HistoriaInsuficiente):
                sin_historia += 1
                continue
            filas.append((resultado.rama, estrato_por_par.get(pares[k]), resultado.alpha_negocio,
                          resultado.limite_superior, float(valor)))
        partes.append(pd.DataFrame(filas, columns=["rama", "estrato", "objetivo", "limite", "vendido"]))
    tabla = pd.concat(partes, ignore_index=True)
    tabla["cubre"] = tabla["vendido"] <= tabla["limite"]
    return tabla, sin_historia


def leer_guardadas(carpeta) -> pd.DataFrame:
    """Los lotes guardados cada semana (`*.csv.gz` de la carpeta, prediccion/lote_servido.py), con las ventanas como
    fechas y los códigos como texto. Sin archivos, una tabla vacía."""
    archivos = sorted(Path(carpeta).glob("*.csv.gz"))
    if not archivos:
        return pd.DataFrame()
    tabla = pd.concat([pd.read_csv(a, dtype={"codigo_item": str, "sucursal": str, "estrato": str}) for a in archivos],
                      ignore_index=True)
    for columna in ("ventana_desde", "ventana_hasta"):
        tabla[columna] = pd.to_datetime(tabla[columna])
    return tabla


def huella_guardadas(carpeta) -> str:
    """Huella de los nombres de los lotes guardados: un lote nuevo pide calcular otra vez, aunque los datos no cambien."""
    nombres = sorted(a.name for a in Path(carpeta).glob("*.csv.gz")) if carpeta else []
    return hashlib.sha256("|".join(nombres).encode()).hexdigest()[:12] if nombres else "ninguna"


def comparar_guardadas(guardadas: pd.DataFrame | None, datos: Datos, mes: pd.Period,
                       factor_ventas: float = 1.0) -> pd.DataFrame:
    """Las predicciones guardadas cuya ventana terminó dentro de `mes` y ya tiene ventas (termina en o antes del último
    dato), frente a lo vendido entre sus fechas. Un par guardado dos veces con la misma ventana cuenta una vez, y los
    productos que ya no están en la foto no se comparan. Mismas columnas que `reconstruir`."""
    columnas = ["rama", "estrato", "objetivo", "limite", "vendido", "cubre"]
    if guardadas is None or guardadas.empty:
        return pd.DataFrame(columns=columnas)
    g = guardadas[(guardadas["ventana_hasta"].dt.to_period("M") == mes)
                  & (guardadas["ventana_hasta"] <= datos.calendario.ultima_fecha)
                  & guardadas["codigo_item"].isin(list(datos.catalogo))]
    g = g.drop_duplicates(["codigo_item", "sucursal", "ventana_desde", "ventana_hasta"], keep="last")
    vendido = []
    for codigo, sucursal, desde, hasta in zip(g["codigo_item"], g["sucursal"], g["ventana_desde"], g["ventana_hasta"]):
        serie = datos.ventas.get((codigo, sucursal))
        vendido.append(0.0 if serie is None else float(serie[(serie.index >= desde) & (serie.index <= hasta)].sum()))
    tabla = g[["rama", "estrato", "objetivo", "limite"]].reset_index(drop=True)
    tabla["vendido"] = np.array(vendido, dtype=float) * factor_ventas
    tabla["cubre"] = tabla["vendido"] <= tabla["limite"]
    return tabla[columnas]


def calcular(datos: Datos, modelo_loader, factor_ventas: float = 1.0, guardadas: pd.DataFrame | None = None) -> dict:
    """El resultado completo del mes evaluado, sin datos del negocio. Si hay predicciones guardadas con su ventana
    terminada en el mes, el estado se decide con ellas y las reconstruidas quedan al lado, como referencia."""
    t0 = time.monotonic()
    mes = mes_evaluado(datos.calendario)
    origenes = origenes_del_mes(datos.calendario.habiles, mes)
    if len(origenes) == 0:
        raise LookupError(f"no hay orígenes cuya ventana termine en {mes}: faltan ventas de ese mes")
    reconstruidas, sin_historia = reconstruir(datos, modelo_loader, origenes, factor_ventas)
    comparables = comparar_guardadas(guardadas, datos, mes, factor_ventas)
    fuente = "guardadas" if not comparables.empty else "reconstruidas"
    filas = comparables if fuente == "guardadas" else reconstruidas
    if filas.empty:
        raise LookupError("ningún par servido tiene historia suficiente en los orígenes del mes")
    grupos = coberturas(filas)
    referencia = {}
    if fuente == "guardadas":
        grupos_reconstruidas = coberturas(reconstruidas)
        referencia = {"reconstruidas": {"filas": int(len(reconstruidas)), **evaluar(grupos_reconstruidas),
                                        "grupos": grupos_reconstruidas}}
    return {
        "hu": "INV-73",
        "mes_evaluado": str(mes),
        "fecha_datos": datos.calendario.ultima_fecha.date().isoformat(),
        "fecha_inventario": datos.fecha_inventario.date().isoformat(),
        "origenes": {"n": int(len(origenes)), "desde": origenes[0].date().isoformat(),
                     "hasta": origenes[-1].date().isoformat(), "horizonte": HORIZONTE},
        "fuente": fuente,
        **referencia,
        "version_datos": version_datos(datos),
        "version_modelo": version_modelo(modelo_loader.modelos_dir),
        "simulada": None if factor_ventas == 1.0 else factor_ventas,
        "filas": int(len(filas)),
        "sin_historia": sin_historia,
        "regla": {"tolerancia": TOLERANCIA, "limite": LIMITE, "minimo_filas": MINIMO_FILAS},
        **evaluar(grupos),
        "grupos": grupos,
        "calculado_en": datetime.now(UTC).isoformat(timespec="seconds"),
        "segundos": round(time.monotonic() - t0, 1),
    }


# ── MLflow ────────────────────────────────────────────────────────────────

def _nombre(grupo: dict) -> str:
    return grupo["rama"] + (f"_{grupo['estrato']}" if grupo["estrato"] else "")


def buscar_evaluado(mlflow, huella_datos: str, huella_modelo: str, huella_lotes: str = "ninguna"):
    """(run_id, resultado) de la última corrida no simulada con las mismas versiones y los mismos lotes guardados, o
    None."""
    experimento = mlflow.get_experiment_by_name(EXPERIMENTO)
    if experimento is None:
        return None
    runs = mlflow.search_runs(
        experiment_ids=[experimento.experiment_id], max_results=1, order_by=["attributes.start_time DESC"],
        filter_string=(f"tags.version_datos = '{huella_datos}' and tags.version_modelo = '{huella_modelo}' "
                       f"and tags.guardadas = '{huella_lotes}' and tags.simulada = 'no'"),
        output_format="list")
    if not runs:
        return None
    run_id = runs[0].info.run_id
    return run_id, mlflow.artifacts.load_dict(f"runs:/{run_id}/calibracion.json")


def registrar(mlflow, resultado: dict) -> str:
    """Un run por corrida en EXPERIMENTO, con las cifras por grupo, las versiones y el resultado completo."""
    mlflow.set_experiment(EXPERIMENTO)
    simulada = resultado["simulada"]
    nombre = f"calibracion_{resultado['mes_evaluado']}" + (f"_simulada_{simulada}" if simulada else "")
    with mlflow.start_run(run_name=nombre) as run:
        mlflow.set_tags({"hu": "INV-73", "estado": resultado["estado"], "fuente": resultado["fuente"],
                         "mes_evaluado": resultado["mes_evaluado"], "simulada": str(simulada) if simulada else "no",
                         "version_datos": resultado["version_datos"]["huella"],
                         "version_modelo": resultado["version_modelo"],
                         "guardadas": resultado.get("huella_guardadas", "ninguna"),
                         "acciones": "; ".join(f"{a['rama']}: {a['accion']}" for a in resultado["acciones"]) or "ninguna"})
        if "reconstruidas" in resultado:
            mlflow.set_tags({"reconstruidas_estado": resultado["reconstruidas"]["estado"]})
        mlflow.log_params({"fecha_datos": resultado["fecha_datos"], "fecha_inventario": resultado["fecha_inventario"],
                           "origenes": resultado["origenes"]["n"], "origen_desde": resultado["origenes"]["desde"],
                           "origen_hasta": resultado["origenes"]["hasta"], "horizonte": HORIZONTE,
                           "tolerancia": TOLERANCIA, "limite": LIMITE, "minimo_filas": MINIMO_FILAS})
        metricas = {"fuera": resultado["fuera"], "filas": resultado["filas"], "segundos": resultado["segundos"]}
        if "reconstruidas" in resultado:
            metricas["reconstruidas_fuera"] = resultado["reconstruidas"]["fuera"]
        if resultado["desvio_maximo"] is not None:
            metricas["desvio_maximo"] = resultado["desvio_maximo"]
        for grupo in resultado["grupos"]:
            metricas[f"cobertura_{_nombre(grupo)}"] = grupo["cobertura"]
            metricas[f"filas_{_nombre(grupo)}"] = grupo["filas"]
        mlflow.log_metrics(metricas)
        mlflow.log_dict(resultado, "calibracion.json")
    return run.info.run_id


def correr(bodega, modelo_loader, mlflow, salida: Path, factor_ventas: float = 1.0, forzar: bool = False,
           guardadas_dir: Path | None = None) -> dict:
    """La corrida mensual: si las versiones y los lotes guardados ya se evaluaron (y no es simulada ni forzada), devuelve
    el último resultado; si no, calcula y registra. Escribe el resultado en `salida` en los dos casos."""
    datos = cargar_datos(bodega)
    lotes = huella_guardadas(guardadas_dir)
    previo = None
    if factor_ventas == 1.0 and not forzar:
        previo = buscar_evaluado(mlflow, version_datos(datos)["huella"], version_modelo(modelo_loader.modelos_dir), lotes)
    if previo:
        run_id, resultado = previo
        resultado = {**resultado, "reutilizado": True, "run_id": run_id}
        print(f"sin datos nuevos: {resultado['mes_evaluado']} ya se evaluó (run {run_id}), estado {resultado['estado']}")
    else:
        guardadas = leer_guardadas(guardadas_dir) if guardadas_dir else None
        resultado = {**calcular(datos, modelo_loader, factor_ventas, guardadas), "huella_guardadas": lotes}
        resultado = {**resultado, "reutilizado": False, "run_id": registrar(mlflow, resultado)}
        print(f"calibración de {resultado['mes_evaluado']} con las predicciones {resultado['fuente']}: "
              f"{resultado['estado']}, {resultado['fuera']} grupos fuera, {resultado['origenes']['n']} orígenes, "
              f"{resultado['segundos']} s (run {resultado['run_id']})")
    Path(salida).write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return resultado


def mlflow_responde(uri: str) -> bool:
    try:
        with urllib.request.urlopen(f"{uri.rstrip('/')}/health", timeout=10) as respuesta:
            return respuesta.status == 200
    except OSError:
        return False


def main(argv=None) -> int:
    """Códigos de salida: 0 (calculado o sin datos nuevos), 1 (error) y 2 (MLflow no responde)."""
    raiz = Path(__file__).resolve().parents[2]
    p = argparse.ArgumentParser(description="Monitoreo mensual de la calibración del pronóstico (INV-73)")
    p.add_argument("--bd", default=os.environ.get("CALIBRACION_BD"),
                   help="URL de SQLAlchemy de la bodega; sin ella, la del servicio (POSTGRES_*)")
    p.add_argument("--modelos", type=Path, default=Path(os.environ.get("MODELOS_DIR") or raiz / "models"))
    p.add_argument("--mlflow", default=os.environ.get("MLFLOW_TRACKING_URI", MLFLOW_DEFECTO))
    p.add_argument("--salida", type=Path, default=Path("calibracion.json"))
    p.add_argument("--simular-descalibracion", type=float, default=1.0, metavar="FACTOR",
                   help="multiplica lo vendido para probar el aviso; el run queda marcado como simulado")
    p.add_argument("--forzar", action="store_true", help="calcula aunque las versiones ya se hayan evaluado")
    p.add_argument("--guardadas", type=Path, metavar="CARPETA",
                   help="carpeta con los lotes guardados cada semana (*.csv.gz de predicciones/ en S3)")
    args = p.parse_args(argv)
    if args.simular_descalibracion <= 0:
        p.error("--simular-descalibracion debe ser mayor que 0")
    if not mlflow_responde(args.mlflow):
        print(f"MLflow no responde en {args.mlflow}", file=sys.stderr)
        return 2

    import mlflow

    from core.database import crear_engine
    from core.modelo_loader import ModeloLoader
    from prediccion.bodega import BodegaPostgres

    if args.bd is None:
        from core.config import settings
        args.bd = settings.DATABASE_URL
    mlflow.set_tracking_uri(args.mlflow)
    loader = ModeloLoader(args.modelos)
    loader.cargar_todos()
    try:
        correr(BodegaPostgres(crear_engine(args.bd)), loader, mlflow, args.salida, args.simular_descalibracion,
               args.forzar, args.guardadas)
    except (LookupError, CalendarioInsuficiente) as e:
        print(f"no se pudo calcular: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
