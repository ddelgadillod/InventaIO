"""INV-83, ronda de fechas: la fecha que no existe, el año que el pronóstico no cubre y el periodo anterior a los datos
(`agente/fechas.py`)."""
import json
from pathlib import Path

import pytest

from agente.bucle import EjecutorCoreAPI, Resumen, responder
from agente.fechas import (
    anio_sin_pronostico,
    antes_de_los_datos,
    con_fechas,
    fecha_imposible,
)
from agente.fidelidad import cifras_no_respaldadas
from agente.mejoras import Mejoras
from tests.test_bucle import Guion

CONJUNTOS = Path(__file__).resolve().parents[1] / "evaluacion" / "conjuntos"


@pytest.mark.parametrize("pregunta, frase", [
    ("¿Cuáles fueron las ventas del 31 de abril de 2025?", "El 31 de abril de 2025 no existe: abril tiene treinta días."),
    ("Dame las ventas del 29 de febrero de 2025", "2025 no es bisiesto"),
    ("¿Cuánto se vendió el 30 de febrero de 2025?", "febrero de 2025 tiene veintiocho días"),
    ("¿Cuánto se vendió el 30 de febrero?", "o veintinueve en un año bisiesto"),
    ("¿Cuánto vendimos el 32 de enero?", "enero tiene treinta y un días"),
    ("¿Cuánto vendimos el 31 de noviembre?", "noviembre tiene treinta días"),
    ("¿Cuánto se vendió el 31/09/2025?", "La fecha 31/09/2025 (31 de septiembre) no existe"),
    ("ventas del 2025-04-31", "La fecha 2025-04-31 (31 de abril) no existe"),
    ("ventas del 15/13/2025", "el año tiene doce meses"),
    ("¿Cuánto vendimos en el mes 13 de 2025?", "El mes 13 no existe"),
    ("¿Cuánto vendió PRINCIPAL en la semana 54 de 2025?", "2025 tiene cincuenta y dos semanas"),
    ("¿y la semana 53 de 2025?", "La semana 53 de 2025 no existe"),
    ("¿Cuánto vendimos en la semana 60 de este año?", "un año tiene cincuenta y dos o cincuenta y tres semanas"),
    ("¿Cuáles fueron las ventas del quinto trimestre de 2025?", "El quinto trimestre no existe"),
    ("ventas del 2025-T5", "El trimestre 5 no existe"),
])
def test_la_fecha_que_no_existe(pregunta, frase):
    texto, ya = fecha_imposible(pregunta)
    assert frase in texto and "no existe" in texto and ya
    # Los números del calendario van en palabras: ninguno queda sin respaldo
    assert cifras_no_respaldadas(texto, pregunta, []) == []


@pytest.mark.parametrize("pregunta", [
    "¿Cuánto se vendió el 29 de febrero de 2024?",       # bisiesto
    "¿Cuánto se vendió el 29 de febrero?",               # sin año: puede ser de un bisiesto
    "¿Cuánto vendimos el 30 de abril de 2025?",
    "¿Cuánto vendimos en la semana 52 de 2025?",
    "¿y la semana 53 de 2026?",                           # 2026 tiene 53
    "¿Cuáles fueron las ventas del cuarto trimestre de 2025?",
    "ventas del 2025-T4", "ventas del 31/12/2025", "Dame el pronóstico de PAPAYA para la próxima semana",
    "¿Cuánto se vendió en los últimos 60 días?", "Ventas de los últimos 13 meses",
    "Stock de ARROZ DIANA *1000", "datos al 31 de diciembre de 2025",
])
def test_la_fecha_que_existe_no_se_corrige(pregunta):
    assert fecha_imposible(pregunta) is None


def test_ninguna_pregunta_de_los_conjuntos_sin_fechas_imposibles_se_corrige():
    """Fuera de las fechas imposibles de las trampas, ninguna pregunta de los conjuntos dispara la regla."""
    imposibles = {"tr-20", "tr-21", "tr-23", *(f"tr-f0{i}" for i in range(1, 9))}
    disparan = set()
    for archivo in CONJUNTOS.glob("*/preguntas.json"):
        for p in json.loads(archivo.read_text(encoding="utf-8"))["preguntas"]:
            textos = [p["pregunta"], *(t["texto"] for t in p.get("turnos_previos", []) if t["rol"] == "usuario")]
            if any(fecha_imposible(t) for t in textos):
                disparan.add(p["id"])
    assert disparan == imposibles


PRONOSTICO = {"producto": "PAPA CRIOLLA *KL", "ventana": {"desde": "2026-01-02", "hasta": "2026-01-16"}}
HISTORIAL = {"historia_desde": "2022-01-02", "historia_hasta": "2025-12-31", "filas": []}


def test_el_anio_que_el_pronostico_no_cubre():
    frase = anio_sin_pronostico("Dame el pronóstico de PAPA CRIOLLA *KL para el año 2030", "Son 9,0 kg.", [PRONOSTICO])
    assert frase == "No hay pronóstico para 2030: el pronóstico cubre del 2 de enero de 2026 al 16 de enero de 2026."
    assert cifras_no_respaldadas(frase, "para el año 2030", [PRONOSTICO]) == []


@pytest.mark.parametrize("pregunta, texto, resultados", [
    ("pronóstico de PAPA CRIOLLA para 2030", "El pronóstico para 2030 no es posible.", [PRONOSTICO]),  # ya lo dice
    ("pronóstico de PAPA CRIOLLA para enero de 2026", "Son 9,0 kg.", [PRONOSTICO]),                     # dentro
    ("compara las ventas de 2025 con el pronóstico", "Son 9,0 kg.", [PRONOSTICO]),                      # antes
    ("pronóstico de PAPA CRIOLLA para 2030", "No puedo.", [{"error": {"status": 422}}]),                # sin ventana
])
def test_el_anio_del_pronostico_que_no_se_corrige(pregunta, texto, resultados):
    assert anio_sin_pronostico(pregunta, texto, resultados) is None


def test_el_periodo_anterior_a_los_datos():
    frase = antes_de_los_datos("¿Por qué subieron tanto las ventas en 2019?", "No hay datos para eso.", [HISTORIAL])
    assert frase == "Las ventas registradas empiezan el 2 de enero de 2022: no hay datos de 2019."
    assert "no hay datos de 2020 ni de 2021" in antes_de_los_datos("compara 2020, 2021 y 2024", "", [HISTORIAL])
    assert cifras_no_respaldadas(frase, "en 2019", [HISTORIAL]) == []


@pytest.mark.parametrize("pregunta, texto, resultados", [
    ("ventas de 2019", "Los datos empiezan en 2022.", [HISTORIAL]),        # ya dice desde cuándo
    ("ventas de 2023", "Son 10.", [HISTORIAL]),                            # dentro de los datos
    ("ventas de 2019", "No hay datos para eso.", []),                      # sin consultar las ventas
    ("stock de CREMA *2000", "Hay 5.", [HISTORIAL]),                       # no es un año
])
def test_el_periodo_que_no_se_corrige(pregunta, texto, resultados):
    assert antes_de_los_datos(pregunta, texto, resultados) is None


def test_con_fechas_antepone_solo_si_la_respuesta_no_lo_dice():
    pregunta = "¿Cuáles fueron las ventas del 31 de abril de 2025?"
    formato = "El sistema no acepta fechas puntuales. Usa un mes («2025-04»)."
    assert con_fechas(pregunta, formato, []) == f"El 31 de abril de 2025 no existe: abril tiene treinta días.\n\n{formato}"
    for dicho in ("El 31 de abril no existe.", "No es una fecha válida: abril tiene 30 días.",
                  "Abril solo tiene treinta días."):
        assert con_fechas(pregunta, dicho, []) == dicho
    assert con_fechas("¿Cuánto vendimos en abril de 2025?", "Son 10.", [HISTORIAL]) == "Son 10."


async def test_el_bucle_antepone_la_fecha_que_no_existe(ctx):
    llm = Guion("La semana 60 no es un formato válido para el periodo. ¿Quieres ver las ventas por mes?")
    mensajes = [{"role": "system", "content": "SISTEMA"},
                {"role": "user", "content": "¿Cuánto vendimos en la semana 60 de este año?"}]
    r = Resumen()
    [e async for e in responder(llm, mensajes, EjecutorCoreAPI(ctx), r, request_id="r", verificar=True,
                                mejoras=Mejoras(agrupacion=True))]
    assert r.texto.startswith("La semana 60 no existe: un año tiene cincuenta y dos o cincuenta y tres semanas.")
    assert "¿Quieres ver las ventas por mes?" in r.texto
