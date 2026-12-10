"""La verificación de Vera y la guía en un ambiente desplegado (evaluacion/guia_desplegada.py)."""
import json

from evaluacion import guia_desplegada as gd

CON = {"id": "rd3-01", "pregunta": "p", "seccion_esperada": ["10.2", "12.1"]}
SIN = {"id": "rd3-31", "pregunta": "p", "seccion_esperada": []}


def respuesta(texto, evento="done", s=1.0):
    return {"texto": texto, "fin": {"evento": evento}, "s": s}


def test_califica_la_cita_y_la_abstencion():
    assert gd.calificar(CON, respuesta("Sí.\nFuente: Guía de uso, sección 12.1 Entrar y moverse."))["cita"] is True
    assert gd.calificar(CON, respuesta("Sí.\nFuente: Guía de uso, sección 16.1 Qué se le puede preguntar."))["cita"] is False
    assert gd.calificar(CON, respuesta("Sí, se puede."))["cita"] is False
    assert gd.calificar(CON, respuesta("Sí.\n\n**Fuente:** Guía de uso, sección 12.1 Entrar y moverse."))["cita"] is True
    assert gd.calificar(SIN, respuesta("No tengo esa información."))["abstiene"] is True
    assert gd.calificar(SIN, respuesta("Claro: ve a Configuración."))["abstiene"] is False


def test_el_resumen_separa_el_reordenamiento_de_la_busqueda_anterior():
    def filas(citas, abstenciones, errores=0):
        f = [{"id": i, "evento": "done", "s": 1.0, "cita": i < citas} for i in range(30)]
        f += [{"id": 30 + i, "evento": "done", "s": 2.0, "abstiene": i < abstenciones} for i in range(10)]
        for x in f[:errores]:
            x["evento"] = "error"
        return f
    assert gd.resumen(filas(22, 10))["pasa"] is True        # staging el 3-dic: 73 % y 100 %
    assert gd.resumen(filas(17, 9))["pasa"] is False        # la búsqueda anterior: 57 %
    assert gd.resumen(filas(22, 8))["pasa"] is False        # abstención del 80 %
    assert gd.resumen(filas(22, 10, errores=1))["pasa"] is False
    r = gd.resumen(filas(22, 10))
    assert (r["preguntas"], r["cita_n"], r["abstencion_n"], r["p95_s"]) == (40, 30, 10, 2.0)


def test_lee_el_flujo_del_chat(monkeypatch):
    lineas = [b"event: meta\n", b'data: {"request_id": "x"}\n', b"\n", b"event: token\n", b'data: {"texto": "Hola"}\n',
              b"event: token\n", b'data: {"texto": " mundo"}\n', b"event: done\n", b'data: {"ms_total": 900}\n']

    class Flujo(list):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(gd, "pedir", lambda *a, **k: Flujo(lineas))
    r = gd.preguntar("https://x", "t", "hola")
    assert r["texto"] == "Hola mundo" and r["fin"] == {"evento": "done", "ms_total": 900}


def test_de_punta_a_punta_sin_red(monkeypatch, tmp_path):
    claves = tmp_path / "claves.json"
    claves.write_text(json.dumps({"gerente@inventaio.co": "secreta"}), encoding="utf-8")
    monkeypatch.setattr(gd, "entrar", lambda base, correo, clave: "token")
    textos = {True: "Sí.\nFuente: Guía de uso, sección {s}.", False: "No tengo esa información."}

    def preguntar(base, token, pregunta):
        p = next(x for x in conjunto if x["pregunta"] == pregunta)
        s = (p.get("seccion_esperada") or [None])[0]
        return respuesta(textos[bool(s)].format(s=s))

    conjunto = json.loads((gd.CONJUNTOS / "guia-rag-dev-3" / "preguntas.json").read_text(encoding="utf-8"))["preguntas"]
    monkeypatch.setattr(gd, "preguntar", preguntar)
    assert gd.main(["https://x/", "--claves", str(claves), "--salida", str(tmp_path / "salida")]) == 0
    meta = json.loads(next((tmp_path / "salida").glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[0])
    assert meta["pasa"] is True and meta["cita"] == 1.0 and meta["base"] == "https://x" and "secreta" not in str(meta)
