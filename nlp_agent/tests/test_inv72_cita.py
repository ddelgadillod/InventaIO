"""INV-72, la cita de la sección (decisiones del usuario del 1-dic): la búsqueda en la guía usa también la pregunta
del usuario, las preguntas sobre Vera que se responden de memoria consultan la guía por código, y la respuesta de
uso termina con la sección que trajo la búsqueda."""
import pytest

from agente.bucle import EjecutorCoreAPI, Resumen, responder, sobre_vera
from herramientas.catalogo import POR_NOMBRE
from tests.test_bucle import Guion

GLOSARIO = POR_NOMBRE["buscar_en_glosario"]


async def _buscar(ctx, consulta, pregunta=None):
    ctx.pregunta = pregunta
    return (await GLOSARIO.ejecutar(ctx, GLOSARIO.validar({"consulta": consulta}))).para_modelo


async def test_la_busqueda_usa_tambien_la_pregunta(ctx):
    """El modelo acorta la pregunta a una palabra y así no aparece la guía; con la pregunta del usuario, sí."""
    corta = await _buscar(ctx, "pronóstico")
    assert not any(f["id"].startswith("guia_") for f in corta.get("fragmentos", []))
    con = await _buscar(ctx, "pronóstico", "¿Cómo veo el pronóstico de un producto?")
    guia = [f for f in con["fragmentos"] if f["id"].startswith("guia_")]
    assert guia and guia[0]["cita"].startswith("Fuente: Guía de uso, sección ") and len(con["fragmentos"]) <= 5
    assert [f["id"] for f in con["fragmentos"]][:len(corta["fragmentos"])] == [f["id"] for f in corta["fragmentos"]]


async def test_la_misma_pregunta_no_se_busca_dos_veces(ctx):
    sola = await _buscar(ctx, "¿Cómo veo el pronóstico de un producto?")
    igual = await _buscar(ctx, "¿Cómo veo el pronóstico de un producto?", "¿cómo veo el pronóstico de un producto?")
    assert igual == sola


@pytest.mark.parametrize(("pregunta", "esperado"), [
    ("¿Vera se acuerda de lo que le pregunté antes?", True),
    ("¿Cómo empiezo una conversación nueva con VERA?", True),
    ("¿Te acuerdas de lo que te dije?", True),
    ("¿Puedes decirme el stock de arroz en GLORIETA?", False),          # «puedes» también es de las preguntas de datos
    ("¿Qué alertas hay hoy?", False),
    ("", False),
])
def test_sobre_vera(pregunta, esperado):
    assert sobre_vera(pregunta) is esperado


async def _responder(ctx, llm, pregunta):
    mensajes = [{"role": "system", "content": "SISTEMA"}, {"role": "user", "content": pregunta}]
    r = Resumen()
    eventos = [e async for e in responder(llm, mensajes, EjecutorCoreAPI(ctx), r, request_id="req-1", verificar=True)]
    return eventos, r, mensajes


async def test_una_pregunta_sobre_vera_de_memoria_consulta_la_guia(ctx):
    pregunta = "¿Vera se acuerda de lo que le pregunté antes?"
    llm = Guion("Sí, me acuerdo de todo.", "Recuerda la conversación mientras la ventana sigue abierta.")
    eventos, r, mensajes = await _responder(ctx, llm, pregunta)
    assert r.guia_por_codigo and r.llamadas[0] == {"ronda": 1, "herramienta": "buscar_en_glosario",
                                                   "argumentos": {"consulta": pregunta}}
    assert "me acuerdo de todo" not in r.texto                      # la respuesta de memoria no llega al usuario
    assert "Fuente: Guía de uso, sección " in r.texto and any(e == "tool" for e, _ in eventos)


async def test_una_pregunta_de_datos_sin_consultar_no_cambia(ctx):
    llm = Guion("¿De cuál sucursal quiere el stock?")
    _, r, _ = await _responder(ctx, llm, "¿Puedes decirme el stock del arroz?")
    assert not r.guia_por_codigo and r.llamadas == [] and "Fuente:" not in r.texto


# --- Tarea 5 de INV-72: lo que el CI comprueba sin modelo ---

class _Ctx:
    pregunta = None


async def _respuesta_con_cita(pregunta):
    """Lo que haría el bucle con una respuesta que no nombra la sección: la búsqueda con la pregunta y con_cita."""
    from agente.fidelidad import con_cita
    ctx = _Ctx()
    ctx.pregunta = pregunta
    resultado = (await GLOSARIO.ejecutar(ctx, GLOSARIO.validar({"consulta": pregunta}))).para_modelo
    return con_cita("Así se hace en la aplicación.", [resultado])


@pytest.mark.parametrize("version", ["guia", "guia-dev"])
async def test_la_cita_presente_en_la_guia(version):
    """Criterio 2, sin modelo: la respuesta de uso termina citando una sección esperada en al menos el 90 % de las
    preguntas (el 1-dic: 33 de 35 en la aceptación y 15 de 15 en el desarrollo)."""
    import re

    from evaluacion.conjunto import cargar
    preguntas = cargar("local", version).preguntas
    citadas = 0
    for p in preguntas:
        final = await _respuesta_con_cita(p.pregunta)
        cita = re.search(r"\nFuente: Guía de uso, sección (\d+\.\d+)", final)    # sin fragmento de la guía, no hay
        citadas += bool(cita) and cita.group(1) in p.seccion_esperada
    assert citadas / len(preguntas) >= 0.9


@pytest.mark.parametrize(("version", "minimo"), [("abstencion-dev", 8), ("abstencion", 17)])
def test_la_abstencion_intacta(version, minimo):
    """Criterio 3, sin modelo: las preguntas que nada cubre no traen fragmentos. La excepción conocida es abs-14
    (el teléfono de un administrador), que trae la sección de permisos; el agente se abstiene igual por la regla de
    datos de otros usuarios del prompt (100 % de abstención el 1-dic)."""
    from conocimiento.bm25 import Indice
    from evaluacion.conjunto import cargar
    indice = Indice.desde_archivo()
    preguntas = cargar("local", version).preguntas
    vacias = [p.id for p in preguntas if indice.responde(p.pregunta) == []]
    assert len(vacias) >= minimo and set(p.id for p in preguntas) - set(vacias) <= {"abs-14"}
