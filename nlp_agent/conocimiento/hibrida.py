"""
Búsqueda híbrida de la guía y el glosario (INV-72, docs/INV-72-rag-hibrido.md, secciones 3.3 a 3.5).

- **Fusión por rango recíproco** (Cormack, Clarke y Büttcher, 2009): cada fragmento suma 1 / (60 + su posición)
  en la lista del BM25 (los de puntaje mayor que cero) y en la del coseno (todos). Sin pesos ni nada que ajustar;
  a igual puntaje gana el id menor, para que sea determinista.
- **Abstención:** responde si el BM25 pasa su umbral doble o si el mejor coseno llega a `UMBRAL_COSENO`. Los
  embeddings siempre tienen un vecino más cercano, por eso el umbral. Se calibra solo con conjuntos de desarrollo
  (`evaluacion.rag_calibrar`), nunca con el de decisión.
- **Respaldo:** si los embeddings fallan o tardan más de 2 s, se usa el BM25 solo, y el resultado lo dice.

Segunda ronda (enmienda 1 del preregistro, 1-dic): la lista del BM25 pesa el doble en la fusión, para que el glosario
no pierda su fragmento, y si el coseno no llega al umbral, el BM25 solo responde con una cobertura de la consulta de
al menos 0,65 (la de siempre es 0,5): así calla preguntas cercanas al tema que comparten palabras con la guía. Los dos
valores se calibraron con desarrollo (`evaluacion.rag_recuperacion calibrar --ronda 2`).
"""
import asyncio
import time
from dataclasses import dataclass, field

from conocimiento.bm25 import Encontrado, Indice
from conocimiento.embeddings import Titan, coseno

K_RRF = 60
# Calibrado el 1-dic con `evaluacion.rag_recuperacion calibrar` (sección 3.4), solo con desarrollo: 75 positivos (el
# glosario y guia-dev) y 15 negativos (abstencion-dev y las consultas «fuera» del glosario). AUC del coseno 0,978; la
# puerta del coseno sola responde el 85 % de los positivos sin falsos positivos. Es el menor coseno de un positivo por
# encima del negativo más alto (0,424682, «discriminar entre productos surtidos en el lineal…»). MLflow:
# experimento rag-recuperacion, run «calibración del umbral del coseno»
UMBRAL_COSENO: float | None = 0.424856
ESPERA_S = 2.0
# Enmienda 1 (segunda ronda): calibrados con el glosario, guia-dev, abstencion-dev y guia-rag-dev de la ronda 1
PESO_BM25 = 2.0
COBERTURA_SIN_COSENO = 0.65


@dataclass
class Busqueda:
    encontrados: list[Encontrado]
    modo: str                                   # «hibrida» o «bm25» (el respaldo)
    coseno_max: float | None = None
    pasa_bm25: bool = False
    pasa_coseno: bool = False
    error: str | None = None
    ms: float = 0.0
    # La guarda de latencia (formulario del 1-dic): lo que tardaría dentro de AWS = el cómputo local de la búsqueda
    # más la latencia que reporta Bedrock del embedding (0 si salió de la caché); sin la red del equipo local
    ms_embedding: float = 0.0
    ms_aws: float | None = None
    # Para la evaluación: las dos listas y la fusión completas, en orden
    bm25: list[tuple[str, float]] = field(default_factory=list)
    cosenos: list[tuple[str, float]] = field(default_factory=list)
    fusion: list[tuple[str, float]] = field(default_factory=list)


def fusionar(*listas: list[str], k: int = K_RRF, pesos: tuple[float, ...] | None = None) -> list[tuple[str, float]]:
    """Cada fragmento suma peso / (k + su posición) en cada lista; sin pesos, todas pesan 1."""
    puntaje: dict[str, float] = {}
    for n, lista in enumerate(listas):
        peso = pesos[n] if pesos else 1.0
        for posicion, i in enumerate(lista, 1):
            puntaje[i] = puntaje.get(i, 0.0) + peso / (k + posicion)
    return sorted(puntaje.items(), key=lambda x: (-x[1], x[0]))


class Hibrida:
    def __init__(self, indice: Indice, vectores: dict[str, list[float]], proveedor, umbral: float | None = UMBRAL_COSENO,
                 k_rrf: int = K_RRF, espera_s: float = ESPERA_S, peso_bm25: float = PESO_BM25,
                 cobertura_sin_coseno: float = COBERTURA_SIN_COSENO):
        self.indice, self.vectores, self.proveedor = indice, vectores, proveedor
        self.umbral, self.k_rrf, self.espera_s = umbral, k_rrf, espera_s
        self.peso_bm25, self.cobertura_sin_coseno = peso_bm25, cobertura_sin_coseno
        self._por_id = {f["id"]: f for f in indice.fragmentos}

    @classmethod
    def desde_archivos(cls, region: str = "us-east-2", espera_s: float = ESPERA_S) -> "Hibrida":
        from conocimiento.vectores import cargar
        _, vectores = cargar()
        return cls(Indice.desde_archivo(), vectores, Titan(region, espera_s), espera_s=espera_s)

    async def cosenos(self, consulta: str) -> list[tuple[str, float]]:
        q = await asyncio.wait_for(self.proveedor.vector(consulta), self.espera_s)
        return sorted(((i, coseno(q, v)) for i, v in self.vectores.items()), key=lambda x: (-x[1], x[0]))

    async def _cosenos_medidos(self, consulta: str) -> tuple[list[tuple[str, float]], float, float]:
        """Los cosenos, el tiempo del embedding visto desde aquí y el que reporta Bedrock (0 si vino de la caché)."""
        antes = getattr(self.proveedor, "llamadas", 0)
        inicio = time.perf_counter()
        q = await asyncio.wait_for(self.proveedor.vector(consulta), self.espera_s)
        ms_embedding = (time.perf_counter() - inicio) * 1000
        nueva = getattr(self.proveedor, "llamadas", 0) > antes
        ms_bedrock = getattr(self.proveedor, "ms_bedrock", {}).get(consulta.strip(), 0.0) if nueva else 0.0
        cosenos = sorted(((i, coseno(q, v)) for i, v in self.vectores.items()), key=lambda x: (-x[1], x[0]))
        return cosenos, ms_embedding, ms_bedrock

    async def buscar(self, consulta: str, k: int = 3) -> Busqueda:
        inicio = time.perf_counter()
        bm25 = [(e.fragmento["id"], e.puntaje) for e in self.indice.buscar(consulta, len(self.indice.fragmentos))]
        pasa_bm25 = bool(self.indice.responde(consulta))
        try:
            cosenos, ms_embedding, ms_bedrock = await self._cosenos_medidos(consulta)
        except Exception as e:        # noqa: BLE001 — cualquier falla de Bedrock deja el BM25 solo (sección 3.5)
            return Busqueda(self.indice.responde(consulta, k), "bm25", pasa_bm25=pasa_bm25, error=type(e).__name__,
                            ms=(time.perf_counter() - inicio) * 1000, bm25=bm25)
        if self.umbral is None:
            raise RuntimeError("UMBRAL_COSENO sin calibrar: correr evaluacion.rag_calibrar")
        coseno_max = cosenos[0][1] if cosenos else None
        pasa_coseno = coseno_max is not None and coseno_max >= self.umbral
        # Enmienda 1: sin el coseno, el BM25 necesita cubrir más de la consulta que su umbral de siempre
        pasa_bm25_solo = pasa_bm25 and bool(bm25) and self.indice.cobertura(consulta, bm25[0][0]) >= self.cobertura_sin_coseno
        fusion = fusionar([i for i, _ in bm25], [i for i, _ in cosenos], k=self.k_rrf, pesos=(self.peso_bm25, 1.0))
        encontrados = [Encontrado(self._por_id[i], round(p, 6)) for i, p in fusion[:k]] if pasa_bm25_solo or pasa_coseno else []
        ms = (time.perf_counter() - inicio) * 1000
        return Busqueda(encontrados, "hibrida", coseno_max, pasa_bm25, pasa_coseno, ms=ms, bm25=bm25, cosenos=cosenos,
                        fusion=fusion, ms_embedding=ms_embedding, ms_aws=ms - ms_embedding + ms_bedrock)

    async def responde(self, consulta: str, k: int = 3) -> list[Encontrado]:
        return (await self.buscar(consulta, k)).encontrados
