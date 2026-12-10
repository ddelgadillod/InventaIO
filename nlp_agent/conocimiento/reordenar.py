"""
El reordenamiento de la búsqueda de la guía con Qwen (INV-72, tercera ronda; docs/INV-72-rag-hibrido.md, enmienda 2).

Sin umbral, la búsqueda híbrida tiene la sección correcta entre sus 10 primeros fragmentos en todas las preguntas de
desarrollo; lo que fallaba era decidir cuáles responden y cuándo ninguno. Aquí el mismo modelo de Vera (Qwen3-32B en
Bedrock, Ohio) lee los candidatos y elige hasta 3, en orden, o ninguno: eso es también la abstención. Si el modelo
falla o responde algo que no se entiende, queda la búsqueda híbrida de la segunda ronda (con su umbral).

Los candidatos son la unión de los 10 primeros de cada texto buscado (la consulta del modelo y la pregunta del
usuario), sin repetir y con un máximo de 15, en el orden de la fusión.
"""
import json
import re
import time
from dataclasses import dataclass, field

from conocimiento.bm25 import Encontrado
from conocimiento.hibrida import Hibrida, fusionar

CANDIDATOS = 10
MAX_CANDIDATOS = 15
MAX_ELEGIDOS = 3
# El texto completo de cada fragmento (en promedio unos 450 caracteres): con 400, «qué pasa si escribo mal el nombre
# de un producto» quedaba fuera, porque esa frase está al final de un fragmento largo (desarrollo, 1-dic)
LARGO_TEXTO = 1600
PROMPT = """Eres el buscador de la guía de uso y del glosario de InventAI/o, una aplicación de inventarios. Recibes la \
pregunta de un usuario y fragmentos numerados. Elige los fragmentos que sirven para responderla, del más útil al menos \
útil, como máximo 3. Si ninguno la responde (la pregunta es de otro tema o pide algo que la guía no dice), devuelve una \
lista vacía. No elijas un fragmento solo porque comparte palabras con la pregunta: tiene que contener la respuesta. Si \
la pregunta pide hacer algo que ningún fragmento describe, la lista va vacía aunque los fragmentos hablen del mismo tema.

Responde solo con JSON, sin explicación: {{"fragmentos": [números]}}

Pregunta: {pregunta}

Fragmentos:
{fragmentos}"""


@dataclass
class Reordenado:
    encontrados: list[Encontrado]
    modo: str                                    # «reordenada», o «hibrida» si el modelo falló
    candidatos: list[str] = field(default_factory=list)
    elegidos: list[int] = field(default_factory=list)
    error: str | None = None
    ms: float = 0.0
    tokens_entrada: int = 0
    tokens_salida: int = 0


def _seccion(f: dict) -> str:
    return f.get("seccion") or f.get("parte") or "Glosario"


def texto_prompt(pregunta: str, fragmentos: list[dict]) -> str:
    lineas = [f"[{n}] ({_seccion(f)}) {f['titulo']}: {' '.join(f['texto'].split())[:LARGO_TEXTO]}"
              for n, f in enumerate(fragmentos, 1)]
    return PROMPT.format(pregunta=pregunta.strip(), fragmentos="\n".join(lineas))


def leer_eleccion(texto: str, n: int) -> list[int]:
    """Los números elegidos, en orden, sin repetir y dentro del rango; un texto sin JSON válido es un error."""
    limpio = re.sub(r"<think>.*?</think>", "", texto or "", flags=re.S)
    m = re.search(r"\{.*\}", limpio, flags=re.S)
    if not m:
        raise ValueError("sin JSON")
    elegidos = json.loads(m.group(0)).get("fragmentos")
    if not isinstance(elegidos, list):
        raise ValueError("sin lista")
    salida = []
    for x in elegidos:
        if isinstance(x, int) and 1 <= x <= n and x not in salida:
            salida.append(x)
    return salida[:MAX_ELEGIDOS]


class Reordenador:
    def __init__(self, hibrida: Hibrida, llm):
        self.hibrida, self.llm = hibrida, llm

    def candidatos(self, cosenos: dict[str, list[str]]) -> list[dict]:
        """La unión de los 10 primeros de la fusión de cada texto (sin umbral), en orden y sin repetir. `cosenos` va de
        cada texto a sus fragmentos ordenados por coseno."""
        h, vistos, salida = self.hibrida, set(), []
        for texto, cos in cosenos.items():
            bm25 = [e.fragmento["id"] for e in h.indice.buscar(texto, len(h.indice.fragmentos))]
            for i, _ in fusionar(bm25, cos, k=h.k_rrf, pesos=(h.peso_bm25, 1.0))[:CANDIDATOS]:
                if i not in vistos:
                    vistos.add(i)
                    salida.append(h._por_id[i])
        return salida[:MAX_CANDIDATOS]

    async def buscar(self, pregunta: str, *otros: str) -> Reordenado:
        inicio = time.perf_counter()
        textos = [t for t in (pregunta, *otros) if t]
        try:
            cosenos = {t: [i for i, _ in await self.hibrida.cosenos(t)] for t in textos}
        except Exception as e:  # noqa: BLE001 — sin embeddings, la híbrida cae al BM25 (sección 3.5)
            b = await self.hibrida.buscar(pregunta)
            return Reordenado(b.encontrados, b.modo, error=type(e).__name__, ms=(time.perf_counter() - inicio) * 1000)
        frags = self.candidatos(cosenos)
        try:
            r = await self.llm.chat([{"role": "user", "content": texto_prompt(pregunta, frags)}])
            elegidos = leer_eleccion(r.texto, len(frags))
        except Exception as e:  # noqa: BLE001 — el modelo falló o respondió algo que no se entiende
            b = await self.hibrida.buscar(pregunta)
            return Reordenado(b.encontrados, "hibrida", [f["id"] for f in frags], error=type(e).__name__,
                              ms=(time.perf_counter() - inicio) * 1000)
        # Si eligió al menos uno, se completa hasta 3 con el orden de la fusión; si no eligió ninguno, se abstiene
        orden = elegidos + [n for n in range(1, len(frags) + 1) if n not in elegidos] if elegidos else []
        return Reordenado([Encontrado(frags[n - 1], round(1.0 / k, 4)) for k, n in enumerate(orden[:MAX_ELEGIDOS], 1)],
                          "reordenada",
                          [f["id"] for f in frags], elegidos, None, (time.perf_counter() - inicio) * 1000,
                          r.metricas.tokens_prompt, r.metricas.tokens_respuesta)
