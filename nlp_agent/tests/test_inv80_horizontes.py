"""INV-80: Vera con los pronósticos de 7 y 30 días hábiles. El plazo va en el pedido, los textos usan el horizonte que
devuelve el servicio y el cierre dice los días de ese horizonte (docs/INV-80-requerimientos.md)."""
import json
from datetime import date

import pytest

from agente.fidelidad import verificar
from herramientas import catalogo as cat
from herramientas.base import ErrorArgumentos
from herramientas.catalogo import POR_NOMBRE, horizonte_texto, resolver_fecha, veredicto

HOY = date(2026, 11, 18)


@pytest.fixture(autouse=True)
def hoy_fijo(monkeypatch):
    monkeypatch.setattr(cat, "hoy", lambda: HOY)


def _ultimo_cuerpo(core_api):
    return json.loads([p for p in core_api.peticiones if p.url.path == "/api/ml/predict"][-1].content)


def test_horizonte_en_palabras():
    assert horizonte_texto({"horizonte_dias": 7}) == "7 días hábiles"
    assert horizonte_texto({}) == horizonte_texto(None) == "15 días hábiles"


async def test_el_plazo_de_una_semana_pide_el_horizonte_de_7(ctx, core_api):
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA", "plazo": 7}))
    assert _ultimo_cuerpo(core_api) == {"producto_id": "P1632", "sucursal_id": "GLORIETA", "horizonte": 7}
    assert r.para_modelo["horizonte"] == "7 días hábiles"


async def test_sin_plazo_sigue_en_15(ctx, core_api):
    h = POR_NOMBRE["pronosticar_demanda"]
    r = await h.ejecutar(ctx, h.validar({"producto": "huevos", "sucursal": "GLORIETA"}))
    assert _ultimo_cuerpo(core_api)["horizonte"] == 15 and r.para_modelo["horizonte"] == "15 días hábiles"


def test_solo_7_15_o_30():
    with pytest.raises(ErrorArgumentos):
        POR_NOMBRE["pronosticar_demanda"].validar({"producto": "huevos", "plazo": 10})


def test_el_veredicto_dice_el_horizonte():
    texto = veredicto(100.0, 300.0, None, False, con_cifras=True, horizonte="30 días hábiles")
    assert "en 30 días hábiles" in texto


def test_el_cierre_dice_los_dias_del_horizonte():
    pronostico = {"fecha_dato": "2026-09-30", "fecha_operacion": "2026-12-13", "horizonte_dias": 30,
                  "ventana": {"desde": "2026-12-14", "hasta": "2027-01-13"}, "filas": [{"demanda": "1.400 unidades"}]}
    assert verificar("Son 1.400 unidades.", "", [pronostico]).cierre() == (
        "Pronóstico de los 30 días hábiles desde el 13 de diciembre (14 de diciembre al 13 de enero de 2027). "
        "Ventas cargadas hasta el 30 de septiembre de 2026.")


@pytest.mark.parametrize("texto", ["2028", "el 2028", "en el 2028", "en el año 2028", "el año 2028"])
def test_un_anio_suelto_es_de_enero_a_diciembre(texto):
    assert resolver_fecha(texto, HOY) == (date(2028, 1, 1), date(2028, 12, 31))


def test_un_mes_suelto_sigue_siendo_el_mas_cercano():
    assert resolver_fecha("enero", HOY) == (date(2027, 1, 1), date(2027, 1, 31))
