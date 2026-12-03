"""INV-72, criterio 6 (docs/VERA-ALUCINACION-Y-METRICAS.md, sección 6, fase 3): cada código o nombre de producto,
sucursal o fecha de la respuesta viene de una herramienta, de la pregunta o de las instrucciones de Vera. Los casos
son de corridas reales (sin cifras del negocio)."""
import pytest

from agente.fidelidad import entidades, entidades_no_respaldadas

RES_PAPAYA = [{"producto": "PAPAYA  DULCINEA *KL", "codigo": "P1834", "ventana": {"desde": "2026-01-02", "hasta": "2026-01-16"},
               "mismo_periodo_anio_anterior": {"PRINCIPAL": {"periodo": "2 ene a 16 ene 2025"}}}]


def test_extrae_codigos_nombres_y_fechas():
    t = ("Para PAPAYA DULCINEA *KL (P1834) en **LA 21**. Por ahora la IA y el CSV no aplican; del 2 de enero de 2026 "
         "al 2026-01-16, como en diciembre de 2025. En PRINCIPAL 1.308 unidades.")
    e = entidades(t)
    assert ("codigo", "P1834") in e and ("nombre", "PAPAYA DULCINEA *KL") in e and ("nombre", "LA 21") in e
    assert ("nombre", "PRINCIPAL") in e and not any(v.startswith(("IA", "CSV", "LA 21. P")) for _, v in e)
    assert {v for t_, v in e if t_ == "fecha"} == {"2 de enero de 2026", "2026-01-16", "diciembre de 2025"}


def test_respaldadas_por_las_herramientas():
    t = ("El pronóstico de PAPAYA DULCINEA *KL (P1834) en PRINCIPAL va del 2 de enero al 16 de enero de 2026; en el mismo "
         "periodo de 2025 (2 de enero a 16 de enero de 2025) se vendió menos.")
    assert entidades_no_respaldadas(t, "¿Cuánto se venderá de papaya?", RES_PAPAYA) == []


@pytest.mark.parametrize(("texto", "malas"), [
    ("Se vendieron GALLINAS RITZ en LA 21.", ["GALLINAS RITZ"]),            # «GALL RITZ * 6» eran galletas (18-nov)
    ("El pronóstico va hasta el 16 de enero de 2025.", ["16 de enero de 2025"]),
    ("Pregúntele a la sucursal NORTE.", ["NORTE"]),
    ("Revise el código P9999.", ["P9999"]),
])
def test_detecta_lo_que_no_viene_de_ninguna_parte(texto, malas):
    res = [{"filas": [{"producto": "GALL RITZ * 6", "sucursal": "LA 21", "hasta": "2026-01-16"}]}]
    assert entidades_no_respaldadas(texto, "pregunta", res) == malas


def test_la_pregunta_y_las_instrucciones_tambien_respaldan():
    contexto = "¿Cómo va GLORIETA en marzo de 2026?\nComo gerente, el usuario ve las tres sucursales (PRINCIPAL, LA 21 y GLORIETA)."
    assert entidades_no_respaldadas("GLORIETA vendió más que LA 21 en marzo de 2026.", contexto, []) == []


def test_mes_y_anio_por_separado():
    """«diciembre de 2025» cuando la herramienta trae el periodo «diciembre» y los años aparte (inv82-b, 1-dic)."""
    res = [{"consulta": {"periodo": "diciembre"}, "filas": [{"año": 2024}, {"año": 2025}]}]
    assert entidades_no_respaldadas("Del periodo de diciembre de 2024 a diciembre de 2025.", "", res) == []
    assert entidades_no_respaldadas("Y en marzo de 2025 también.", "", res) == ["marzo de 2025"]


def test_dia_sin_anio_y_hora_inventados_en_un_saludo():
    """v1-46 (2-dic): «Hoy, 15 de octubre, … a las 10:00 AM» sin consultar nada."""
    texto = "Buen día, gerente. Hoy, 15 de octubre, el inventario está actualizado a las 10:00 AM."
    assert entidades_no_respaldadas(texto, "Hola Inventaio, como va todo el dia de hoy?", []) == ["15 de octubre", "10:00 AM."]


def test_dia_sin_anio_y_hora_respaldados():
    assert entidades_no_respaldadas("Del 1 de enero al 15 de marzo de 2025.", "", [{"desde": "2025-01-01", "hasta": "2025-03-15"}]) == []
    assert entidades_no_respaldadas("¿El 5 de mayo?", "¿Qué pasó el 5 de mayo?", []) == []
    assert entidades_no_respaldadas("Se cargó a las 08:30 a. m.", "", [{"ts": "2025-12-31T08:30:00"}]) == []
    assert entidades("Los pedidos son los días 2 y 16 de cada mes; la proporción es 3:1.") == []
