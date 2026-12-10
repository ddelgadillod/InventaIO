"""
Embeddings para la búsqueda híbrida de la guía (INV-72, docs/INV-72-rag-hibrido.md, sección 3.1).

- `Titan`: Amazon Titan Text Embeddings V2 en Bedrock, con vectores de 1024 dimensiones normalizados. Las
  credenciales salen de la cadena estándar de AWS (AWS_PROFILE en local, el rol de la máquina en staging), nunca
  del repositorio. Guarda en memoria los vectores de las últimas 256 consultas.
- `Simulado`: determinista y sin red, para el CI (que no tiene credenciales de AWS) y las pruebas. Reparte las
  palabras normalizadas y sus trozos de 4 letras en las dimensiones con un hash; no es semántico, pero se comporta
  como un vector: textos parecidos dan cosenos altos.

Sin numpy: el agente no lo trae y el corpus es pequeño (135 fragmentos × 1024 dimensiones).
"""
import asyncio
import base64
import hashlib
import json
import math
import struct
from collections import OrderedDict

from conocimiento.bm25 import _sin_numero, palabras

MODELO_TITAN = "amazon.titan-embed-text-v2:0"
DIMENSIONES = 1024
MAX_CACHE = 256


def texto_fragmento(f: dict) -> str:
    """Lo que se convierte en vector: lo mismo que indexa el BM25 (título, «También se dice», sección y texto)."""
    partes = [f["titulo"], f.get("tambien", ""), _sin_numero(f.get("seccion", "")), f["texto"]]
    return "\n".join(p for p in partes if p)


def huella(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:12]


def normalizar(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else v


def coseno(a: list[float], b: list[float]) -> float:
    """Con vectores normalizados, el coseno es el producto punto."""
    return sum(x * y for x, y in zip(a, b))


def codificar(v: list[float]) -> str:
    return base64.b64encode(struct.pack(f"<{len(v)}f", *v)).decode("ascii")


def decodificar(texto: str) -> list[float]:
    crudo = base64.b64decode(texto)
    return list(struct.unpack(f"<{len(crudo) // 4}f", crudo))


class _ConCache:
    """Los vectores de las últimas consultas, para no pagar dos veces la misma pregunta en una conversación."""

    def __init__(self) -> None:
        self._cache: OrderedDict[str, list[float]] = OrderedDict()
        self.llamadas = 0              # las que de verdad fueron al proveedor
        self.tokens = 0

    async def vector(self, texto: str) -> list[float]:
        clave = texto.strip()
        if clave in self._cache:
            self._cache.move_to_end(clave)
            return self._cache[clave]
        v = await self._calcular(clave)
        self.llamadas += 1
        self._cache[clave] = v
        if len(self._cache) > MAX_CACHE:
            self._cache.popitem(last=False)
        return v

    async def _calcular(self, texto: str) -> list[float]:
        raise NotImplementedError


class Titan(_ConCache):
    nombre = MODELO_TITAN

    def __init__(self, region: str = "us-east-2", espera_s: float = 2.0) -> None:
        super().__init__()
        self.region, self.espera_s = region, espera_s
        self._cliente = None
        # La latencia que reporta Bedrock de cada consulta (sin la red): la estimación de lo que tarda dentro de AWS
        self.ms_bedrock: dict[str, float] = {}

    def _crear(self):
        from botocore.config import Config
        from botocore.session import Session
        return Session().create_client("bedrock-runtime", region_name=self.region, config=Config(
            connect_timeout=self.espera_s, read_timeout=self.espera_s, retries={"max_attempts": 1}))

    def _invocar(self, texto: str) -> tuple[list[float], int]:
        if self._cliente is None:
            self._cliente = self._crear()
        r = self._cliente.invoke_model(modelId=MODELO_TITAN, contentType="application/json", accept="application/json",
                                       body=json.dumps({"inputText": texto, "dimensions": DIMENSIONES, "normalize": True}))
        cuerpo = json.loads(r["body"].read())
        latencia = (r.get("ResponseMetadata") or {}).get("HTTPHeaders", {}).get("x-amzn-bedrock-invocation-latency")
        if latencia is not None:
            self.ms_bedrock[texto] = float(latencia)
        return cuerpo["embedding"], int(cuerpo.get("inputTextTokenCount", 0))

    async def _calcular(self, texto: str) -> list[float]:
        v, tokens = await asyncio.to_thread(self._invocar, texto)
        self.tokens += tokens
        return v

    def vector_sincrono(self, texto: str) -> list[float]:
        """Para generar los vectores del corpus (conocimiento.vectores), sin bucle de eventos."""
        v, tokens = self._invocar(texto)
        self.tokens += tokens
        return v


class Simulado(_ConCache):
    """Determinista y sin red (CI y pruebas)."""
    nombre = "simulado"

    def __init__(self, dimensiones: int = DIMENSIONES) -> None:
        super().__init__()
        self.dimensiones = dimensiones

    def vector_sincrono(self, texto: str) -> list[float]:
        v = [0.0] * self.dimensiones
        rasgos = palabras(texto)
        rasgos += [p[i:i + 4] for p in rasgos for i in range(max(len(p) - 3, 1))]
        for r in rasgos:
            h = hashlib.sha1(r.encode("utf-8")).digest()
            v[int.from_bytes(h[:4], "little") % self.dimensiones] += 1.0 if h[4] % 2 else -1.0
        return normalizar(v)

    async def _calcular(self, texto: str) -> list[float]:
        return self.vector_sincrono(texto)
