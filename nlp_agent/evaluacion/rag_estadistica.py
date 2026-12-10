"""
Estadística de la evaluación del RAG (INV-72, docs/INV-72-rag-hibrido.md, sección 6.6). Python puro: corre en el CI.

- Proporciones: intervalo de Wilson del 95 %.
- Promedios: bootstrap de percentiles del 95 %, 10 000 remuestreos, semilla 72. La unidad es la pregunta: con
  varias corridas, primero se promedia cada pregunta.
- Diferencias entre sistemas: bootstrap pareado por pregunta y, para aciertos sí/no, la prueba exacta de McNemar.
- Umbral: curva ROC, AUC (Mann-Whitney) con bootstrap estratificado y el índice de Youden.
- Concordancia con personas: kappa de Cohen con bootstrap.
"""
import math
import random
from collections.abc import Callable, Sequence

Z95 = 1.959963984540054
REMUESTREOS = 10_000
SEMILLA = 72


def wilson(aciertos: int, n: int, z: float = Z95) -> tuple[float, float, float]:
    if n == 0:
        return (float("nan"),) * 3
    p = aciertos / n
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    radio = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return p, max(0.0, centro - radio), min(1.0, centro + radio)


def _percentiles(valores: list[float]) -> tuple[float, float]:
    valores = sorted(valores)
    n = len(valores)
    return valores[int(0.025 * (n - 1))], valores[int(math.ceil(0.975 * (n - 1)))]


def por_pregunta(grupos: Sequence[Sequence[float]]) -> list[float]:
    """El promedio de cada pregunta sobre sus corridas (sin las que no tienen valor)."""
    return [sum(g) / len(g) for g in grupos if len(g)]


def bootstrap(valores: Sequence[float], estadistico: Callable[[list[float]], float] | None = None,
              remuestreos: int = REMUESTREOS, semilla: int = SEMILLA) -> tuple[float, float, float]:
    """El estadístico (por defecto, la media) y su intervalo de percentiles del 95 %."""
    valores = list(valores)
    if not valores:
        return (float("nan"),) * 3
    f = estadistico or (lambda v: sum(v) / len(v))
    azar = random.Random(semilla)
    n = len(valores)
    muestras = [f([valores[azar.randrange(n)] for _ in range(n)]) for _ in range(remuestreos)]
    return (f(valores), *_percentiles(muestras))


def bootstrap_pareado(a: Sequence[float], b: Sequence[float], remuestreos: int = REMUESTREOS,
                      semilla: int = SEMILLA) -> tuple[float, float, float]:
    """La diferencia media a − b, pregunta por pregunta, y su intervalo."""
    if len(a) != len(b):
        raise ValueError("las dos listas deben tener las mismas preguntas en el mismo orden")
    return bootstrap([x - y for x, y in zip(a, b)], remuestreos=remuestreos, semilla=semilla)


def mcnemar_exacto(solo_a: int, solo_b: int) -> float:
    """Valor p bilateral de la prueba exacta de McNemar: las preguntas que acierta solo uno de los dos sistemas."""
    n = solo_a + solo_b
    if n == 0:
        return 1.0
    cola = sum(math.comb(n, i) for i in range(min(solo_a, solo_b) + 1)) / 2 ** n
    return min(1.0, 2 * cola)


def auc(positivos: Sequence[float], negativos: Sequence[float]) -> float:
    """Probabilidad de que un positivo puntúe más que un negativo (los empates cuentan la mitad)."""
    if not positivos or not negativos:
        return float("nan")
    gana = sum((p > q) + 0.5 * (p == q) for p in positivos for q in negativos)
    return gana / (len(positivos) * len(negativos))


def auc_con_intervalo(positivos: Sequence[float], negativos: Sequence[float], remuestreos: int = 2_000,
                      semilla: int = SEMILLA) -> tuple[float, float, float]:
    """AUC con bootstrap estratificado: se remuestrean por separado los positivos y los negativos."""
    pos, neg = list(positivos), list(negativos)
    if not pos or not neg:
        return (float("nan"),) * 3
    azar = random.Random(semilla)
    muestras = [auc([pos[azar.randrange(len(pos))] for _ in pos], [neg[azar.randrange(len(neg))] for _ in neg])
                for _ in range(remuestreos)]
    return (auc(pos, neg), *_percentiles(muestras))


def roc(positivos: Sequence[float], negativos: Sequence[float]) -> list[dict]:
    """Los puntos de la curva: con cada umbral, la sensibilidad y la tasa de falsos positivos (puntaje ≥ umbral)."""
    umbrales = sorted(set(positivos) | set(negativos), reverse=True)
    puntos = [{"umbral": float("inf"), "sensibilidad": 0.0, "falsos_positivos": 0.0}]
    for u in umbrales:
        puntos.append({"umbral": u, "sensibilidad": sum(p >= u for p in positivos) / max(len(positivos), 1),
                       "falsos_positivos": sum(q >= u for q in negativos) / max(len(negativos), 1)})
    return puntos


def umbral_youden(items: Sequence[tuple[bool, bool, float]], sin_falsos: bool = True) -> dict:
    """El umbral τ del coseno (docs/INV-72-rag-hibrido.md, sección 3.4). `items` son (es_positivo, pasa_bm25, coseno).

    Se calibra la puerta del coseno sola («coseno ≥ τ»), no la regla completa: los positivos de desarrollo ya los
    responde el BM25 (con ellos se calibró), así que con la regla completa cualquier τ alto empata y el empate
    apagaría el coseno. Maximiza el índice de Youden; con `sin_falsos`, solo entre los τ que dejan todos los
    negativos por debajo. A igual índice, gana el τ más alto. También informa cómo queda la regla completa."""
    positivos = [x for x in items if x[0]]
    negativos = [x for x in items if not x[0]]
    candidatos = sorted({c for _, _, c in items} | {1.0 + 1e-9}, reverse=True)
    mejor = None
    for u in candidatos:
        tpr = sum(x[2] >= u for x in positivos) / max(len(positivos), 1)
        fpr = sum(x[2] >= u for x in negativos) / max(len(negativos), 1)
        if sin_falsos and fpr > 0:
            continue
        j = tpr - fpr
        if mejor is None or j > mejor["youden"] + 1e-12:
            mejor = {"umbral": u, "youden": j, "sensibilidad": tpr, "falsos_positivos": fpr}
    u = mejor["umbral"]
    completa = lambda x: x[1] or x[2] >= u  # noqa: E731
    mejor.update({
        "regla_completa_sensibilidad": sum(map(completa, positivos)) / max(len(positivos), 1),
        "regla_completa_falsos_positivos": sum(map(completa, negativos)) / max(len(negativos), 1),
        "positivos_que_rescata_el_coseno": sum(1 for x in positivos if not x[1] and x[2] >= u),
        "negativos_que_pasa_bm25": sum(1 for x in negativos if x[1]),
        "margen": u - max((x[2] for x in negativos), default=0.0),
    })
    return mejor


def kappa(a: Sequence[bool], b: Sequence[bool]) -> float:
    """Kappa de Cohen de dos calificadores con etiquetas sí/no."""
    n = len(a)
    if n == 0 or n != len(b):
        return float("nan")
    observada = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    esperada = pa * pb + (1 - pa) * (1 - pb)
    return 1.0 if esperada == 1 else (observada - esperada) / (1 - esperada)


def kappa_con_intervalo(a: Sequence[bool], b: Sequence[bool], remuestreos: int = REMUESTREOS,
                        semilla: int = SEMILLA) -> tuple[float, float, float]:
    pares = list(zip(a, b))
    if not pares:
        return (float("nan"),) * 3
    azar = random.Random(semilla)
    muestras = []
    for _ in range(remuestreos):
        m = [pares[azar.randrange(len(pares))] for _ in pares]
        k = kappa([x for x, _ in m], [y for _, y in m])
        if not math.isnan(k):
            muestras.append(k)
    return (kappa(a, b), *_percentiles(muestras))
