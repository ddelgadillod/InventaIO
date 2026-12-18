"""
InventAI/o — ML Service: router de predicción
INV-20: POST /api/predict. Desde el fix de la bodega, las features se
calculan en cada petición leyendo dw.* (ver prediccion/features.py y
prediccion/bodega.py), no desde un extracto de la matriz de entrenamiento.
"""
import pandas as pd
from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy.exc import SQLAlchemyError

from core.config import get_settings
from prediccion.features import CalendarioInsuficiente, HistoriaInsuficiente
from prediccion.interpretacion import generar_interpretacion
from prediccion.operacion import (
    dias_habiles_entre,
    fecha_operacion,
    fuera_de_lo_medido,
    ventana,
)
from prediccion.rango import (
    VENTANA,
    FechaInvalida,
    armar_rango,
    resolver_inicio,
    tramos_rango,
    ventas_en,
)
from prediccion.servicio import pronosticar_par
from schemas.prediccion import IntervaloConfianza, PrediccionRequest, PrediccionResponse

router = APIRouter(prefix="/api", tags=["Predicción"])


def _lista(horizontes) -> str:
    """«7, 15 o 30»"""
    h = [str(x) for x in horizontes]
    return h[0] if len(h) == 1 else f"{', '.join(h[:-1])} o {h[-1]}"


def _no_disponible(detalle: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detalle)


def _calendario_insuficiente(e: CalendarioInsuficiente) -> HTTPException:
    return _no_disponible(f"Calendario de la bodega insuficiente: {e}")


def _sin_historia(producto: dict, sucursal: dict, e: HistoriaInsuficiente) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=(f"No hay historia suficiente para producto_id={producto['codigo_item']}, "
                f"sucursal_id={sucursal['nombre']}: {e}"),
    )


@router.post(
    "/predict",
    response_model=PrediccionResponse,
    summary="Predicción de demanda acumulada a 15 días hábiles",
    description=(
        "Predice la demanda acumulada de un producto en una sucursal física para los próximos 15 días "
        "hábiles (Nivel 1, INV-17), con features calculadas desde la bodega de datos a la fecha del último "
        "dato (o a `fecha_corte`). El producto y la sucursal se indican por clave de negocio "
        "(codigo_item, nombre) o por el SERIAL de Postgres (id_producto, id_sucursal)."
    ),
)
def predict(payload: PrediccionRequest, request: Request) -> PrediccionResponse:
    settings = get_settings()
    bodega = request.app.state.bodega
    modelo_loader = request.app.state.modelo_loader
    # INV-80: el de 15 días y los horizontes con modelo propio (7 y 30, si sus paquetes están en models/)
    disponibles = getattr(modelo_loader, "horizontes", [settings.HORIZONTE_SOPORTADO])
    if payload.horizonte not in disponibles:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Los modelos predicen demanda acumulada a {_lista(disponibles)} días hábiles -- "
                f"horizonte={payload.horizonte} no tiene modelo."
            ),
        )
    parametros = modelo_loader.parametros_features

    try:
        producto = bodega.producto(codigo_item=payload.producto_id, id_producto=payload.id_producto)
        if producto is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"Producto no encontrado en la bodega: {payload.producto_id or payload.id_producto}")
        sucursal = bodega.sucursal(nombre=payload.sucursal_id, id_sucursal=payload.id_sucursal)
        if sucursal is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"Sucursal no encontrada en la bodega: {payload.sucursal_id or payload.id_sucursal}")
        if sucursal["tipo"] not in parametros["tipos_sucursal_modelo"]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(f"La sucursal {sucursal['nombre']} ({sucursal['tipo']}) no es una sucursal física: "
                        "el modelo solo se entrenó con PRINCIPAL, LA 21 y GLORIETA."),
            )

        calendario = bodega.calendario()
        if payload.fecha_corte is not None and pd.Timestamp(payload.fecha_corte) > calendario.ultima_fecha:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(f"fecha_corte={payload.fecha_corte} es posterior al último dato de la bodega "
                        f"({calendario.ultima_fecha.date()})."),
            )
        # INV-62: sin fechas, la ventana empieza después de la fecha de operación (hoy); con fecha_corte, después de ella.
        # INV-79: fecha_inicio pasada o futura, y fecha_fin para un rango (prediccion/rango.py).
        try:
            if payload.fecha_corte is not None:
                fecha = calendario.ultimo_habil(payload.fecha_corte)
                inicio = fecha
            else:
                fecha, inicio = resolver_inicio(calendario, payload.fecha_inicio, fecha_operacion(calendario))
            tramos = tramos_rango(calendario, inicio, payload.fecha_fin) if payload.fecha_fin is not None else None
        except FechaInvalida as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))
        # INV-80: un rango del largo exacto de un modelo (7, 15 o 30 días hábiles) se pronostica con ese modelo, con su
        # cantidad de reposición; otro largo, aproximado con el de 15 (INV-79). Con fecha_fin manda el rango
        horizonte = payload.horizonte
        if tramos is not None:
            largo = sum(t.dias_habiles for t in tramos)
            horizonte, tramos = (largo, None) if largo in disponibles else (VENTANA, tramos)
        modelos = modelo_loader.para_horizonte(horizonte) if horizonte != VENTANA else modelo_loader
        ventana_desde, ventana_hasta = ventana(calendario, inicio, horizonte)
        sin_datos = dias_habiles_entre(calendario, fecha, inicio)
        unidades = bodega.ventas_diarias(producto["codigo_item"], sucursal["nombre"], hasta=fecha)
        # lo vendido después de la fecha de los datos, solo para comparar (nunca entra en las features)
        vendido = (bodega.ventas_diarias(producto["codigo_item"], sucursal["nombre"], hasta=calendario.ultima_fecha)
                   if ventana_desde <= calendario.ultima_fecha else None)
    except HistoriaInsuficiente as e:
        raise _sin_historia(producto, sucursal, e)
    except CalendarioInsuficiente as e:
        raise _calendario_insuficiente(e)
    except (SQLAlchemyError, LookupError) as e:
        raise _no_disponible(f"Bodega de datos no disponible: {type(e).__name__}: {e}")

    # INV-22: el cálculo vive en prediccion/servicio.py (lo comparte la
    # recomendación de transferencias); mismos errores que antes.
    try:
        pronostico = pronosticar_par(modelos, producto, sucursal["nombre"], unidades, calendario, fecha, inicio=inicio)
        rango = None
        if tramos:
            q50s = [pronostico.q50] + [pronosticar_par(modelo_loader, producto, sucursal["nombre"], unidades, calendario,
                                                       fecha, inicio=t.inicio).q50 for t in tramos[1:]]
            rango = armar_rango(calendario, tramos, q50s, vendido, fecha)
    except HistoriaInsuficiente as e:
        raise _sin_historia(producto, sucursal, e)
    except CalendarioInsuficiente as e:
        raise _calendario_insuficiente(e)

    interpretacion = generar_interpretacion(
        rama=pronostico.rama,
        prediccion_q50=pronostico.q50,
        limite_superior=pronostico.limite_superior,
        alpha_negocio=pronostico.alpha_negocio,
        horizonte=horizonte,
        se_vende_por_kilo=bool(producto.get("se_vende_por_kilo")),
        venta_anio_anterior=pronostico.venta_anio_anterior,
        piso_temporada=pronostico.piso_temporada,
    )

    return PrediccionResponse(
        producto_id=producto["codigo_item"],
        id_producto=producto["id_producto"],
        sucursal_id=sucursal["nombre"],
        id_sucursal=sucursal["id_sucursal"],
        horizonte_dias=horizonte,
        rama=pronostico.rama,
        prediccion_q50=round(pronostico.q50, 2),
        intervalo_confianza=IntervaloConfianza(
            limite_inferior=0.0,
            limite_superior=round(pronostico.limite_superior, 2),
            alpha_negocio=pronostico.alpha_negocio,
        ),
        interpretacion=interpretacion,
        fecha_features=fecha.date().isoformat(),
        modelo_entrenado_en=modelos.fecha_entrenamiento,
        fecha_datos=fecha.date().isoformat(),
        fecha_operacion=inicio.date().isoformat(),
        ventana_desde=ventana_desde.date().isoformat(),
        ventana_hasta=ventana_hasta.date().isoformat(),
        dias_habiles_sin_datos=sin_datos,
        fuera_de_lo_medido=fuera_de_lo_medido(sin_datos),
        ventas_reales_ventana=ventas_en(vendido, ventana_desde, ventana_hasta, calendario.ultima_fecha),
        rango=rango,
        venta_anio_anterior=(round(pronostico.venta_anio_anterior, 2)
                             if pronostico.venta_anio_anterior is not None else None),
        piso_temporada=round(pronostico.piso_temporada, 2) if pronostico.piso_temporada is not None else None,
    )
