"""INV-72, criterio 5: la regla de adopción preregistrada (docs/INV-72-rag-hibrido.md, sección 7) con datos
sintéticos."""
import pytest

from evaluacion import rag_comparar as rc


def _rec(hits_dev=20, hits_glosario=60, hits_guia=30, abstiene=(10, 8, 18), ms_aws=150.0):
    def filas(n_con, hits, n_sin, abst):
        return ([{"id": f"p{i}", "sin_respuesta": False, "pasa": True, "hit_3": int(i < hits), "ms_aws": ms_aws}
                 for i in range(n_con)]
                + [{"id": f"s{i}", "sin_respuesta": True, "pasa": i >= abst, "hit_3": None} for i in range(n_sin)])
    return {"guia-rag-dev": filas(30, hits_dev, 10, abstiene[0]), "glosario": filas(60, hits_glosario, 0, 0),
            "guia": filas(35, hits_guia, 0, 0), "abstencion-dev": filas(0, 0, 8, abstiene[1]),
            "abstencion": filas(0, 0, 18, abstiene[2])}


def _juez(fidelidad=0.95, cita=0.9, abstencion=1.0, ms=3000.0):
    filas = [{"id": f"p{i}", "corrida": k, "fidelidad": fidelidad, "cita_esperada": cita, "ms_total": ms}
             for i in range(30) for k in (1, 2, 3)]
    return filas + [{"id": f"s{i}", "corrida": k, "abstencion": abstencion, "ms_total": ms} for i in range(10) for k in (1, 2, 3)]


def test_adopta_si_suma_tres_preguntas_y_cumple_las_guardas():
    r = rc.decidir(_rec(20), _rec(23), _juez(), _juez(), juez_valido=True)
    assert r["decision"] == "adopta" and r["d_hit_3_preguntas"] == 3 and r["regla_6"] == "pendiente"
    assert r["solo_hibrida"] == 3 and r["mcnemar_p"] == pytest.approx(0.25) and r["d_hit_3_ic_inf"] <= 0.1 <= r["d_hit_3_ic_sup"]
    assert "| 1. hit@3 en guia-rag-dev (+3 preguntas) | 20 → 23" in rc.tabla(r)


def test_no_adopta_con_dos_preguntas():
    r = rc.decidir(_rec(20), _rec(22), _juez(), _juez(), juez_valido=True)
    assert r["decision"] == "no_adopta" and r["regla_1"] == 0 and "pide 3" in r["motivo"]


@pytest.mark.parametrize(("hibrida", "juez_h", "guarda"), [
    (_rec(23, hits_glosario=59), _juez(), "2"),
    (_rec(23, abstiene=(7, 8, 18)), _juez(), "3"),
    (_rec(23, hits_guia=28), _juez(), "4"),
    (_rec(23), _juez(cita=0.8), "5"),
    (_rec(23, ms_aws=1500.0), _juez(), "5"),
    (_rec(23), _juez(abstencion=0.8), "5"),
])
def test_una_guarda_que_falla_impide_adoptar(hibrida, juez_h, guarda):
    r = rc.decidir(_rec(20), hibrida, _juez(), juez_h, juez_valido=True)
    assert r["decision"] == "no_adopta" and guarda in r["motivo"]


def test_la_latencia_local_no_decide():
    """Formulario del 1-dic: decide lo que tardaría la búsqueda dentro de AWS; el p95 local se reporta."""
    r = rc.decidir(_rec(20), _rec(23), _juez(), _juez(ms=4500.0), juez_valido=True)
    assert r["decision"] == "adopta" and r["d_p95_ms_local"] == 1500.0 and r["busqueda_ms_aws_p95"] == 150.0


def test_la_fidelidad_solo_decide_con_un_juez_valido():
    bajo = _juez(fidelidad=0.7)
    assert rc.decidir(_rec(20), _rec(23), _juez(), bajo, juez_valido=True)["decision"] == "no_adopta"
    r = rc.decidir(_rec(20), _rec(23), _juez(), bajo, juez_valido=False)
    assert r["decision"] == "adopta" and "fidelidad" not in r["regla_5_partes"] and r["d_fidelidad"] == pytest.approx(-0.25)


def test_la_decision_de_punta_a_punta(tmp_path, monkeypatch):
    """Lee las carpetas de rag_recuperacion y rag_juez, escribe la decisión y la registra en MLflow (sección 9.3)."""
    import json

    from evaluacion import rag_recuperacion as rec
    fecha = "2026-12-03"
    for sistema, hits in (("bm25", 20), ("hibrida", 23)):
        for conjunto, filas in _rec(hits).items():
            rec.escribir(tmp_path / f"{fecha}_{sistema}_{conjunto}", f"{sistema}_{conjunto}", filas, {})
        carpeta = tmp_path / f"juez_{sistema}"
        carpeta.mkdir()
        (carpeta / "veredictos.jsonl").write_text("".join(json.dumps(f) + "\n" for f in _juez()), encoding="utf-8")
    kappa = tmp_path / "kappa.json"
    kappa.write_text(json.dumps({"juez_kappa": 0.7, "juez_valido": 1}), encoding="utf-8")
    runs = []

    class Cliente:
        def __init__(self, uri):
            pass

        def experimento(self, nombre, descripcion=None):
            return nombre

        def crear_run(self, exp, nombre, inicio, params, metricas, tags):
            runs.append((exp, nombre, params, metricas, tags))
            return "r1"

        def subir(self, run, ruta):
            pass

        def terminar(self, run, fin):
            pass

    monkeypatch.setattr("evaluacion.registro_mlflow.ClienteMlflow", Cliente)
    assert rc.main(["--fecha", fecha, "--recuperacion", str(tmp_path), "--juez-bm25", str(tmp_path / "juez_bm25"),
                    "--juez-hibrida", str(tmp_path / "juez_hibrida"), "--kappa", str(kappa), "--mlflow"]) == 0
    exp, nombre, params, metricas, tags = runs[0]
    assert exp == "rag-comparacion" and tags["decision"] == "adopta" and metricas["regla_1"] == 1.0
    assert metricas["juez_kappa"] == 0.7 and len(params["preregistro"]) == 12


def test_sin_el_juez_decide_con_los_puntos_1_a_4():
    """Enmienda 1: la segunda ronda se decidió con la recuperación; Vera y el juez no se corrieron."""
    def renombrar(rec):
        rec["guia-rag-dev-2"] = rec.pop("guia-rag-dev")
        return rec
    r = rc.decidir(renombrar(_rec(26)), renombrar(_rec(26)), [], [], None, "guia-rag-dev-2")
    assert r["decision"] == "no_adopta" and r["regla_5"] is None and "no se corrieron" in r["motivo"]
    assert "guia-rag-dev-2 (+3 preguntas)" in rc.tabla(r) and "| sin medir |" in rc.tabla(r)
    r = rc.decidir(renombrar(_rec(20)), renombrar(_rec(23)), [], [], None, "guia-rag-dev-2")
    assert r["decision"] == "pendiente"


def test_la_tercera_ronda_mide_la_latencia_local():
    """Enmienda 2: con el reordenamiento decide el p95 local de la búsqueda (≤ 3 s)."""
    def con_ms(rec, ms):
        for filas in rec.values():
            for f in filas:
                f["ms"] = ms
        return rec
    r = rc.decidir(_rec(20), con_ms(_rec(23), 2500.0), _juez(), _juez(), True, sistema="reordenada")
    assert r["decision"] == "adopta" and r["busqueda_ms_local_p95"] == 2500.0
    r = rc.decidir(_rec(20), con_ms(_rec(23), 3500.0), _juez(), _juez(), True, sistema="reordenada")
    assert r["decision"] == "no_adopta" and r["regla_5_partes"]["latencia"] == 0
