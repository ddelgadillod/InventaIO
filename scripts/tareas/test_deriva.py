"""El PSI de la deriva (scripts/tareas/deriva.py), sin AWS. Desde la raíz: python -m pytest scripts/tareas"""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd

_spec = importlib.util.spec_from_file_location("deriva", Path(__file__).with_name("deriva.py"))
deriva = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deriva)


def test_psi_de_distribuciones_iguales_es_cero_y_crece_con_la_diferencia():
    assert deriva.psi([0.5, 0.5], [0.5, 0.5]) == 0.0
    poca, mucha = deriva.psi([0.5, 0.5], [0.55, 0.45]), deriva.psi([0.5, 0.5], [0.9, 0.1])
    assert 0 < poca < deriva.MODERADA < deriva.FUERTE < mucha


def test_psi_numerica_detecta_un_desplazamiento():
    r = np.random.default_rng(7)
    ref = pd.Series(r.poisson(5, 20000).astype(float))
    assert deriva.psi_numerica(ref, pd.Series(r.poisson(5, 5000).astype(float))) < deriva.MODERADA
    assert deriva.psi_numerica(ref, pd.Series(r.poisson(9, 5000).astype(float))) > deriva.FUERTE
    assert deriva.psi_numerica(pd.Series([1.0] * 10), pd.Series([1.0] * 5)) == 0.0   # sin cortes posibles


def test_psi_de_conteos_con_tramos_fijos():
    ref = pd.Series([1.0] * 60 + [2.0] * 30 + [3.0] * 10)
    assert deriva.psi_conteo(ref, ref) == 0.0
    assert deriva.psi_conteo(ref, ref * 1.6) > deriva.FUERTE      # 2 → 3,2 pasa al tramo de 3 a 5


def test_psi_categorica_con_categorias_nuevas():
    ref = pd.Series(["a"] * 50 + ["b"] * 50)
    assert deriva.psi_categorica(ref, pd.Series(["a"] * 50 + ["b"] * 50)) == 0.0
    assert deriva.psi_categorica(ref, pd.Series(["a"] * 40 + ["b"] * 40 + ["c"] * 20)) > deriva.MODERADA


def _dw(carpeta: Path, dias: int = 450) -> Path:
    r = np.random.default_rng(3)
    fechas = pd.date_range("2025-01-01", periods=dias, freq="D")
    filas = [{"codigo_item": f"{p:05d}", "sucursal": s, "fecha": f.date().isoformat(), "codigo_proveedor": "P",
              "cantidad": float(r.poisson(3) + 1), "valor_unitario": float(1000 + 100 * p), "valor_total": 0.0,
              "costo_unitario": 0.0, "costo_total": 0.0, "en_promocion": bool(r.random() < 0.1),
              "es_devolucion": False, "costo_imputado": False}
             for f in fechas for s in ("A", "B") for p in range(4)]
    pd.DataFrame(filas).to_csv(carpeta / "fact_ventas.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame({"codigo_item": [f"{p:05d}" for p in range(4)], "categoria": ["x", "x", "y", "y"]}).to_csv(
        carpeta / "dim_producto.csv", index=False, encoding="utf-8-sig")
    return carpeta


def test_de_punta_a_punta_estable_y_simulada(tmp_path):
    dw = _dw(tmp_path)
    assert deriva.main(["--dw", str(dw), "--salida", str(tmp_path / "d.json")]) == 0
    r = json.loads((tmp_path / "d.json").read_text(encoding="utf-8"))
    assert r["nivel"] == "estable" and set(r["variables"]) == {"unidades_dia", "precio_unitario", "sucursal",
                                                                 "categoria", "en_promocion"}
    assert r["ventanas"]["actual"][1] == "2026-03-26" and r["filas"]["actual"] == 8 * 7 * 8
    deriva.main(["--dw", str(dw), "--salida", str(tmp_path / "s.json"), "--simular", "3"])
    s = json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))
    assert s["nivel"] == "fuerte" and s["variable_maxima"] == "unidades_dia" and s["simulada"] == 3
