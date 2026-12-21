"""INV-83, ronda de ajuste: el plazo que la pregunta no pide (el «2030» leído como 30 días) y «no está en el catálogo»
en vez de la frase de sin datos cuando solo se consultó un producto que no existe."""
import pytest

from agente.bucle import EjecutorCoreAPI, Resumen, responder
from agente.fidelidad import sin_catalogo
from agente.mejoras import Mejoras, corregir_argumentos, texto_usuario
from tests.test_bucle import Guion

NO_EXISTE = {"resultado": "no_encontrado", "busqueda": "caviar beluga", "total": 0, "indicacion": "…"}


@pytest.mark.parametrize("pregunta, plazo, queda", [
    ("Dame el pronóstico de PAPA CRIOLLA *KL para el año 2030", 30, False),
    ("¿Cuánto se venderá de huevos en 30 días?", 30, True),
    ("Pronóstico de huevos para el próximo mes", 30, True),
    ("¿Cuántos huevos se venden en las próximas 4 semanas?", 30, True),
    ("¿Cuánto venderemos de arroz la próxima semana?", 7, True),
    ("Pronóstico de arroz para los próximos ocho días", 7, True),
    ("Pronóstico de arroz para el 7 de enero", 7, False),
    ("¿Cuánta papa se venderá en GLORIETA?", 15, True),           # 15 no se toca
])
def test_el_plazo_queda_solo_si_la_pregunta_lo_pide(pregunta, plazo, queda):
    texto = texto_usuario([{"role": "user", "content": pregunta}])
    nuevos, correcciones = corregir_argumentos("pronosticar_demanda", {"producto": "x", "plazo": plazo}, texto,
                                               filtros=False, agrupacion=True)
    assert ("plazo" in nuevos) == queda and bool(correcciones) != queda
    otra, _ = corregir_argumentos("historial_ventas", {"plazo": 30}, texto, filtros=False)     # solo el pronóstico
    assert otra == {"plazo": 30}


@pytest.mark.parametrize("texto, esperado", [
    ("No hay datos para eso en el sistema.", "No hay productos con el nombre «caviar beluga» en el catálogo."),
    ("No hay stock de caviar beluga en PRINCIPAL.", "No hay productos con el nombre «caviar beluga» en el catálogo."),
    ("El caviar beluga no está en el catálogo.", None),             # ya lo dice
    ("No hay productos con ese nombre. ¿Tienes el código?", None),
])
def test_sin_catalogo(texto, esperado):
    r = sin_catalogo(texto, [NO_EXISTE])
    assert (r is None) if esperado is None else r.startswith(esperado)


def test_sin_catalogo_solo_si_todo_lo_consultado_no_existe():
    otro = {"filas": [{"producto": "HUEVOS *UND"}], "total": 1}
    assert sin_catalogo("No hay datos para eso en el sistema.", [NO_EXISTE, otro]) is None
    assert sin_catalogo("No hay datos para eso en el sistema.", []) is None
    codigo = {**NO_EXISTE, "busqueda": "P99999"}
    assert sin_catalogo("No hay datos para eso.", [codigo]).startswith("No hay productos con el código «P99999»")
    dos = sin_catalogo("No hay datos.", [NO_EXISTE, {**NO_EXISTE, "busqueda": "mazapán"}])
    assert "«caviar beluga» ni «mazapán»" in dos


async def test_el_bucle_cambia_la_frase_de_sin_datos(ctx):
    llm = Guion([("consultar_inventario", {"producto": "caviar beluga", "sucursal": "PRINCIPAL"}, "c0")],
                "No hay datos para eso en el sistema.")
    mensajes = [{"role": "system", "content": "SISTEMA"},
                {"role": "user", "content": "¿Cuánto stock hay de caviar beluga en PRINCIPAL?"}]
    r = Resumen()
    [e async for e in responder(llm, mensajes, EjecutorCoreAPI(ctx), r, request_id="r", verificar=True,
                                mejoras=Mejoras(agrupacion=True))]
    assert r.texto.startswith("No hay productos con el nombre «caviar beluga» en el catálogo.")
    assert "no hay stock" not in r.texto.lower()
