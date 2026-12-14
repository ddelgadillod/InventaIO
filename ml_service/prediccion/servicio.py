"""
InventAI/o — ML Service: pronóstico de pares producto x sucursal
INV-22: el cálculo que antes vivía en el cuerpo de POST /api/predict, extraído
para que la recomendación de transferencias pronostique con exactamente el
mismo código, en el mismo proceso (sin llamarse por HTTP a sí mismo).

- `pronosticar_par`: un par (lo usa /api/predict).
- `pronosticar_lote`: muchos pares, con una predicción por rama del modelo en
  vez de una por par (lo usa el catálogo completo de transferencias). Da
  exactamente lo mismo que `pronosticar_par` par a par: las features son las
  mismas y `motor.predecir` es `motor.predecir_lote` sobre una fila.

INV-81: en los productos estacionales de la rama intermitente, la mediana y
la cantidad de reposición no bajan de lo vendido en la misma ventana del año
anterior por el crecimiento del negocio (prediccion/temporada.py); la lista de
estacionales y los totales del negocio llegan con el calendario de la bodega.

Sin I/O: recibe la venta diaria ya leída de la bodega. Lanza (o, en el lote,
devuelve) HistoriaInsuficiente, y lanza CalendarioInsuficiente
(prediccion/features.py) igual que antes; el router decide el código HTTP.
"""
from dataclasses import dataclass

import pandas as pd

from prediccion import temporada
from prediccion.features import (
    RANGO_DE_LA_VENTANA,
    Calendario,
    HistoriaInsuficiente,
    determinar_rama,
    factor_calendario,
    features_par,
    fila_para_motor,
)
from prediccion.motor import predecir, predecir_lote


@dataclass(frozen=True)
class Pronostico:
    """Demanda acumulada de un par en el horizonte del modelo (15 días hábiles)."""
    rama: str
    q50: float
    limite_superior: float
    alpha_negocio: float
    venta_anio_anterior: float | None = None     # INV-81: solo si el producto es estacional
    piso_temporada: float | None = None          # INV-81: el piso de temporada, si aplica


def _rango_aa(calendario: Calendario, desde, parametros: dict):
    """INV-81: las fechas del año anterior de la ventana que sigue a `desde` (None si no hay dato)."""
    dias = calendario.proximos_habiles(desde, parametros["horizonte"])
    return temporada.rango_anio_anterior(calendario.habiles, dias[0], dias[-1])


class _Piso:
    """INV-81: el piso de temporada de los pares de una misma fecha de datos; el crecimiento se calcula una vez."""

    def __init__(self, modelo_loader, calendario: Calendario, fecha):
        self.parametros = getattr(modelo_loader, "parametros_temporada", None)
        self.calendario, self.fecha, self._crec = calendario, fecha, None

    def aplicar(self, codigo_item: str, rama: str, q50: float, limite: float, venta_aa: float) -> tuple:
        """(q50, límite, venta del año anterior, piso) con el piso aplicado, o los mismos q50 y límite sin él."""
        if not self.parametros or not self.calendario.estacionales or codigo_item not in self.calendario.estacionales:
            return q50, limite, None, None
        if self._crec is None:
            self._crec = temporada.crecimiento(self.calendario.totales, self.fecha)
        piso = temporada.piso_par(self.parametros, self.calendario.estacionales, codigo_item, rama, venta_aa, self._crec)
        if piso is None:
            return q50, limite, None, None
        return max(q50, piso), max(limite, piso), float(venta_aa), piso


def pronosticar_par(modelo_loader, producto: dict, sucursal: str, unidades: pd.Series,
                    calendario: Calendario, fecha, inicio=None) -> Pronostico:
    """Pronóstico del par con los datos hasta `fecha` (un día hábil de la historia).

    `producto`: fila de dw.dim_producto con los atributos del modelo;
    `unidades`: venta diaria neta del par hasta `fecha`;
    `inicio` (INV-62): fecha de operación; la ventana son los días hábiles que la siguen. Sin ella, los que siguen a `fecha`."""
    parametros = modelo_loader.parametros_features
    factor = (factor_calendario(calendario, inicio, parametros)
              if inicio is not None and pd.Timestamp(inicio) != pd.Timestamp(fecha) else None)
    features = features_par(unidades, calendario, fecha_origen=fecha, fecha_corte_estatica=fecha,
                            parametros=parametros, atributos=producto, factor_calendario_ventana=factor,
                            rango_anio_anterior=_rango_aa(calendario, fecha if inicio is None else inicio, parametros))
    fila = fila_para_motor(features, producto["codigo_item"], sucursal)
    rama = determinar_rama(fila.iloc[0])
    paquete = modelo_loader.get(rama)
    q50, limite_superior = predecir(paquete, fila)
    q50, limite_superior, venta_aa, piso = _Piso(modelo_loader, calendario, fecha).aplicar(
        producto["codigo_item"], rama, q50, limite_superior, features["venta_aa"])
    return Pronostico(rama=rama, q50=q50, limite_superior=limite_superior, alpha_negocio=paquete["alpha_negocio"],
                      venta_anio_anterior=venta_aa, piso_temporada=piso)


def pronosticar_lote(modelo_loader, solicitudes: list, calendario: Calendario, fecha,
                     factor_calendario_ventana: float | None = None, rango_anio_anterior=RANGO_DE_LA_VENTANA) -> list:
    """Pronósticos de muchos pares a la misma `fecha`.

    `solicitudes`: [(producto, sucursal, unidades)] como en pronosticar_par.
    Devuelve, en el mismo orden, un Pronostico o la HistoriaInsuficiente del
    par. `factor_calendario_ventana`: el de la fecha, si ya se calculó (es el
    mismo para todos los pares). `rango_anio_anterior` (INV-81): las fechas del
    año anterior de la ventana; por defecto, las de la que sigue a `fecha`."""
    parametros = modelo_loader.parametros_features
    if rango_anio_anterior is RANGO_DE_LA_VENTANA:
        rango_anio_anterior = _rango_aa(calendario, fecha, parametros)
    piso = _Piso(modelo_loader, calendario, fecha)
    resultados: list = [None] * len(solicitudes)
    filas, posiciones = [], []
    for i, (producto, sucursal, unidades) in enumerate(solicitudes):
        try:
            features = features_par(unidades, calendario, fecha_origen=fecha, fecha_corte_estatica=fecha,
                                    parametros=parametros, atributos=producto,
                                    factor_calendario_ventana=factor_calendario_ventana,
                                    rango_anio_anterior=rango_anio_anterior)
        except HistoriaInsuficiente as e:
            resultados[i] = e
            continue
        filas.append({**features, "codigo_item": producto["codigo_item"], "sucursal": sucursal})
        posiciones.append(i)

    if filas:
        tabla = pd.DataFrame(filas)
        tabla["rama"] = [determinar_rama(fila) for fila in filas]
        for rama, grupo in tabla.groupby("rama", sort=False):
            paquete = modelo_loader.get(rama)
            q50, limite = predecir_lote(paquete, grupo)
            for fila, a, b, codigo, venta in zip(grupo.index, q50, limite, grupo["codigo_item"], grupo["venta_aa"]):
                a, b, venta_aa, valor_piso = piso.aplicar(codigo, rama, float(a), float(b), venta)
                resultados[posiciones[fila]] = Pronostico(rama=rama, q50=a, limite_superior=b,
                                                          alpha_negocio=paquete["alpha_negocio"],
                                                          venta_anio_anterior=venta_aa, piso_temporada=valor_piso)
    return resultados


class PronosticadorNivel1:
    """Adaptador de los modelos de Nivel 1 a la interfaz que usa la
    recomendación de transferencias (`pronosticar_lote(solicitudes, calendario,
    fecha)`). Las pruebas la reemplazan por pronósticos fijos.

    Guarda el factor de calendario por (calendario, fecha): es el mismo para
    todos los pares. La clave conserva el objeto calendario, así que un
    calendario nuevo (la bodega lo relee cada tanto) nunca usa un factor viejo."""

    MAX_FACTORES = 64

    def __init__(self, modelo_loader):
        self.modelo_loader = modelo_loader
        self._factores: dict = {}

    def _factor(self, calendario: Calendario, fecha) -> float:
        clave = (id(calendario), pd.Timestamp(fecha))
        guardado = self._factores.get(clave)
        if guardado is not None and guardado[0] is calendario:
            return guardado[1]
        factor = factor_calendario(calendario, fecha, self.modelo_loader.parametros_features)
        if len(self._factores) >= self.MAX_FACTORES:
            self._factores.clear()
        self._factores[clave] = (calendario, factor)
        return factor

    def pronosticar_lote(self, solicitudes: list, calendario: Calendario, fecha, inicio=None) -> list:
        """`inicio` (INV-62): fecha de operación; la ventana son los días hábiles que la siguen. Sin ella, los que siguen
        a `fecha`."""
        # Atajo del catálogo completo: un par sin ventas no tiene historia
        # (features_par llegaría a la misma conclusión, más tarde).
        resultados = [HistoriaInsuficiente(f"sin ventas del producto en {sucursal}")
                      for _, sucursal, _ in solicitudes]
        con_ventas = [i for i, (_, _, unidades) in enumerate(solicitudes) if not unidades.empty]
        if con_ventas:
            desde = fecha if inicio is None else inicio
            lote = pronosticar_lote(self.modelo_loader, [solicitudes[i] for i in con_ventas], calendario, fecha,
                                    factor_calendario_ventana=self._factor(calendario, desde),
                                    rango_anio_anterior=_rango_aa(calendario, desde,
                                                                  self.modelo_loader.parametros_features))
            for i, resultado in zip(con_ventas, lote):
                resultados[i] = resultado
        return resultados
