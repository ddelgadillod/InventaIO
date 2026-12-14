"""INV-79: el pronóstico para una fecha elegida desde Vera, con el contrato de INV-62 (fecha_inicio y fecha_fin).
El agente resuelve las fechas en español con hoy en Bogotá y manda siempre fechas completas."""
import json
from datetime import date

import pytest

from herramientas import catalogo as cat
from herramientas.catalogo import POR_NOMBRE, resolver_fecha
from herramientas.core_api import ErrorHerramienta

HOY = date(2026, 11, 18)          # miércoles


@pytest.fixture(autouse=True)
def hoy_fijo(monkeypatch):
    monkeypatch.setattr(cat, "hoy", lambda: HOY)


@pytest.mark.parametrize(("texto", "esperado"), [
    ("2026-12-15", (date(2026, 12, 15), None)),
    ("15/12/2026", (date(2026, 12, 15), None)),
    ("15/1", (date(2027, 1, 15), None)),                       # el enero más cercano a noviembre es el que viene
    ("15 de enero", (date(2027, 1, 15), None)),
    ("el 1 de octubre", (date(2026, 10, 1), None)),           # octubre ya pasó: el de este año
    ("1 de octubre de 2025", (date(2025, 10, 1), None)),
    ("mañana", (date(2026, 11, 19), None)),
    ("pasado mañana", (date(2026, 11, 20), None)),
    ("el viernes", (date(2026, 11, 20), None)),
    ("el miércoles", (date(2026, 11, 25), None)),              # hoy es miércoles: el de la semana que viene
    ("la próxima semana", (date(2026, 11, 23), date(2026, 11, 29))),
    ("esta semana", (date(2026, 11, 18), date(2026, 11, 22))),
    ("el próximo mes", (date(2026, 12, 1), date(2026, 12, 31))),
    ("diciembre", (date(2026, 12, 1), date(2026, 12, 31))),
    ("enero de 2027", (date(2027, 1, 1), date(2027, 1, 31))),
    ("fin de mes", (date(2026, 11, 30), None)),
])
def test_resolver_fecha(texto, esperado):
    assert resolver_fecha(texto, HOY) == esperado


@pytest.mark.parametrize("texto", ["31 de febrero de 2026", "el día de la madre", "2026-13-01"])
def test_fechas_que_no_se_entienden(texto):
    with pytest.raises(ErrorHerramienta) as e:
        resolver_fecha(texto, HOY)
    assert e.value.status == 422


def _ultimo_cuerpo(core_api):
    return json.loads([p for p in core_api.peticiones if p.url.path == "/api/ml/predict"][-1].content)


async def test_desde_una_fecha_pasada_se_compara_con_lo_vendido(ctx, core_api):
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "1 de diciembre de 2025"}))
    assert _ultimo_cuerpo(core_api) == {"producto_id": "P1632", "sucursal_id": "GLORIETA", "horizonte": 15,
                                        "fecha_inicio": "2025-12-01"}
    m = r.para_modelo
    assert m["tipo"].startswith("pasado") and m["consulta"] == {"desde": "2025-12-01", "hasta": None}
    assert m["filas"][0]["vendido"] == "3.484 unidades" and m["filas"][0]["diferencia"] == "+11,1 % sobre lo vendido"
    assert [t["etiqueta"] for t in r.data["tarjetas"]] == ["Demanda de la ventana", "Vendido en la ventana", "Diferencia",
                                                           "Datos hasta", "Mismo periodo del año pasado"]
    assert r.data["grafico"]["series"][1]["clave"] == "vendido"


async def test_un_dia_futuro_es_un_reparto_aproximado(ctx, core_api):
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "15 de enero",
                                         "hasta": "15 de enero"}))
    assert _ultimo_cuerpo(core_api)["fecha_inicio"] == "2027-01-15" and _ultimo_cuerpo(core_api)["fecha_fin"] == "2027-01-15"
    m = r.para_modelo
    assert m["tipo"] == "futuro" and m["filas"][0]["rango_aproximado"] == "258 unidades" and m["filas"][0]["metodo"] == "reparto"
    assert "vendido" not in m["filas"][0] and "aproximación" in m["nota"]
    assert r.data["tarjetas"][0]["etiqueta"] == "Pronóstico del rango" and "aproximado" in r.data["tarjetas"][0]["detalle"]


async def test_un_rango_largo_encadena_ventanas(ctx, core_api):
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "2025-10-01",
                                         "hasta": "2025-11-29"}))
    m = r.para_modelo
    assert m["filas"][0]["metodo"] == "ventanas_encadenadas" and m["filas"][0]["dias_habiles"] == 60
    g = r.data["grafico"]
    assert g["x"] == "hasta" and len(g["datos"]) == 4 and [s["clave"] for s in g["series"]] == ["pronostico", "vendido"]
    assert r.data["titulo"] == "Pronóstico · HUEVOS *UND · GLORIETA · 1 oct a 29 nov 2025"


async def test_un_periodo_con_nombre_trae_su_fin(ctx, core_api):
    h = POR_NOMBRE["pronosticar_demanda"]
    await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "la próxima semana"}))
    assert {k: _ultimo_cuerpo(core_api)[k] for k in ("fecha_inicio", "fecha_fin")} == {"fecha_inicio": "2026-11-23",
                                                                                      "fecha_fin": "2026-11-29"}


async def test_varias_sucursales_con_fecha(ctx):
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "desde": "mañana", "hasta": "mañana"}))
    assert r.para_modelo["total"] == 3 and r.data["grafico"]["x"] == "sucursal" and len(r.data["grafico"]["datos"]) == 3


async def test_errores(ctx):
    h = POR_NOMBRE["pronosticar_demanda"]
    with pytest.raises(ErrorHerramienta, match="antes de empezar"):
        await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "15 de diciembre",
                                         "hasta": "1 de diciembre"}))
    with pytest.raises(ErrorHerramienta) as e:          # el Core API rechaza un rango de más de 90 días hábiles
        await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "2026-01-01",
                                         "hasta": "2026-12-31"}))
    assert e.value.status == 422
    assert h.etiqueta(h.validar({"producto": "x", "sucursal": "GLORIETA", "desde": "mañana"})) == \
        "Pronóstico de demanda · GLORIETA · mañana"


async def test_sin_fecha_todo_sigue_igual(ctx, core_api):
    h = POR_NOMBRE["pronosticar_demanda"]
    await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA"}))
    assert _ultimo_cuerpo(core_api) == {"producto_id": "P1632", "sucursal_id": "GLORIETA", "horizonte": 15}


async def test_rango_con_parte_fuera_de_lo_medido(ctx, core_api, monkeypatch):
    """INV-62: diciembre completo con los datos al 30-sep tiene su última ventana a más de 90 días hábiles."""
    from tests import core_falso
    original = core_falso._prediccion_con_fecha

    def con_fuera(*args):
        r = original(*args)
        cuerpo = json.loads(r.content)
        cuerpo["rango"]["fuera_de_lo_medido"] = True
        return core_falso.httpx.Response(200, json=cuerpo)
    monkeypatch.setattr(core_falso, "_prediccion_con_fecha", con_fuera)
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "diciembre"}))
    assert "fuera de lo medido" in r.para_modelo["nota_rango"]
    assert r.data["tarjetas"][0]["tono"] == "atencion" and "fuera de lo medido" in r.data["tarjetas"][0]["detalle"]


def _con_pronostico(monkeypatch, q50: float, vendido_anio_anterior: float):
    """Un producto de temporada: el modelo da q50 y el año anterior se vendió `vendido_anio_anterior` en esas fechas."""
    from tests import core_falso
    original = core_falso._prediccion_con_fecha

    def pronostico(cuerpo, pid, codigo, sucursal, _):
        return original(cuerpo, pid, codigo, sucursal, q50)
    monkeypatch.setattr(core_falso, "_prediccion_con_fecha", pronostico)
    responder = core_falso.CoreFalso._responder

    def ventas(self, request, ruta, q, rol, propia):
        if ruta == "/api/reportes/ventas" and q.get("fecha_fin", "") < "2026":
            return core_falso.httpx.Response(200, json={
                "items": [], "total_cantidad": vendido_anio_anterior, "total_valor": 0, "total_margen": 0, "agrupacion": "mes",
                "fecha_inicio": q["fecha_inicio"], "fecha_fin": q["fecha_fin"], "datos_desde": "2022-01-02",
                "datos_hasta": core_falso.FECHA, "producto": None})
        return responder(self, request, ruta, q, rol, propia)
    monkeypatch.setattr(core_falso.CoreFalso, "_responder", ventas)


async def test_producto_de_temporada_avisa(ctx, core_api, monkeypatch):
    """La galleta de Navidad: 0 de pronóstico del 16 al 24 de diciembre y 685 vendidas un año antes."""
    _con_pronostico(monkeypatch, 0.0, 685.0)
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "16 de diciembre",
                                         "hasta": "24 de diciembre"}))
    m = r.para_modelo
    assert "no tiene en cuenta la temporada" in m["aviso_temporada"] and "GLORIETA" in m["aviso_temporada"]
    assert m["mismo_periodo_anio_anterior"]["GLORIETA"] == {"periodo": "16 dic a 24 dic 2025", "vendido": "685 unidades"}
    ultima = r.data["tarjetas"][-1]
    assert ultima["etiqueta"] == "Mismo periodo del año pasado" and ultima["tono"] == "atencion"
    assert "no considera la temporada" in ultima["detalle"]
    g = r.data["grafico"]                                  # el pronóstico en cero ya no deja la gráfica vacía
    assert [s["clave"] for s in g["series"]] == ["pronostico", "anio_anterior"] and g["datos"][0]["anio_anterior"] == 685.0
    peticion = [p for p in core_api.peticiones if p.url.path == "/api/reportes/ventas"][-1]
    assert dict(peticion.url.params)["fecha_inicio"] == "2025-12-16" and dict(peticion.url.params)["fecha_fin"] == "2025-12-24"


async def test_sin_ventas_el_anio_anterior_no_avisa(ctx, monkeypatch):
    _con_pronostico(monkeypatch, 0.0, 0.0)
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "mañana", "hasta": "mañana"}))
    assert "aviso_temporada" not in r.para_modelo and r.data["tarjetas"][-1]["tono"] == "neutro"
    assert "grafico" not in r.data                        # todo en cero: sin gráfica


def test_grafica_en_cero_no_se_manda():
    from herramientas.base import grafico, tabla
    cero = grafico("barras", "x", [("v", "V")], [{"x": "a", "v": 0}, {"x": "b", "v": None}])
    assert "grafico" not in tabla("T", [], [], 0, grafico=cero)
    assert "grafico" in tabla("T", [], [], 0, grafico=grafico("barras", "x", [("v", "V")], [{"x": "a", "v": 0.4}]))


async def test_con_el_piso_de_temporada_lo_dice_y_no_avisa(ctx, monkeypatch):
    """INV-81: el servicio aplica el piso (`piso_temporada`): Vera lo explica y ya no dice que el modelo ignora la temporada."""
    _con_pronostico(monkeypatch, 700.0, 685.0)
    from tests import core_falso
    previo = core_falso._prediccion_con_fecha

    def con_piso(cuerpo, pid, codigo, sucursal, q50):
        r = previo(cuerpo, pid, codigo, sucursal, q50)
        return core_falso.httpx.Response(r.status_code, json={**r.json(), "piso_temporada": 700.0, "venta_anio_anterior": 685.0})
    monkeypatch.setattr(core_falso, "_prediccion_con_fecha", con_piso)
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "16 de diciembre",
                                         "hasta": "24 de diciembre"}))
    m = r.para_modelo
    assert "aviso_temporada" not in m and "producto de temporada" in m["nota_temporada"] and "GLORIETA" in m["nota_temporada"]
    assert r.data["tarjetas"][-1]["detalle"].endswith("el pronóstico usa la temporada")


async def test_usa_la_venta_del_anio_anterior_del_servicio(ctx, core_api, monkeypatch):
    """INV-81: sin rango, la cifra del año anterior es la del servicio (364 días antes), la misma con que armó el piso."""
    _con_pronostico(monkeypatch, 700.0, 999.0)
    from tests import core_falso
    previo = core_falso._prediccion_con_fecha

    def con_piso(cuerpo, pid, codigo, sucursal, q50):
        r = previo(cuerpo, pid, codigo, sucursal, q50)
        return core_falso.httpx.Response(r.status_code, json={**r.json(), "piso_temporada": 700.0, "venta_anio_anterior": 687.0})
    monkeypatch.setattr(core_falso, "_prediccion_con_fecha", con_piso)
    antes = len([p for p in core_api.peticiones if p.url.path == "/api/reportes/ventas"])
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "desde": "16 de diciembre"}))
    anterior = r.para_modelo["mismo_periodo_anio_anterior"]["GLORIETA"]
    assert anterior["vendido"] == "687 unidades" and anterior["periodo"].startswith("17 dic")
    assert len([p for p in core_api.peticiones if p.url.path == "/api/reportes/ventas"]) == antes
