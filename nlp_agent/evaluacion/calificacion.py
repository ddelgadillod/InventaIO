"""
Calificación de una corrida del spike (INV-30 §4.4; INV-31, criterio 11).

Funciones puras: reciben la pregunta, las llamadas que hizo el modelo, los
resultados que recibió y el texto final, y dicen qué acertó. El diseño (pass^k,
diferencias pareadas, abstención) sigue la §5.1 del documento de Sprint 6.

Fidelidad de cifras (INV-33, criterio 4): la regla es la del verificador del
agente, `agente/fidelidad.py` (Z12): lo que se mide es lo que el agente revisa.
Es una heurística: lo que marca se revisa a mano.

INV-33 (§3f, decisiones del 23-oct):
- **Herramienta en dos cifras:** `herramienta` es la del modelo (lo que pidió en la primera ronda; la meta de 85 %
  se mide aquí) y `herramienta_ejecutada`, la de lo que se consultó después de la guarda de argumentos. El acierto
  usa la ejecutada, porque es lo que recibe el usuario; sin guarda, las dos son iguales.
- **Aclaración con opciones:** cuando la herramienta trajo opciones (candidatos, productos o categorías), la
  aclaración cuenta solo si nombra al menos 2.
- **Marca de «sin datos con contenido»** (`agente/fidelidad.py`): no entra en el acierto; se revisa a mano.
"""
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

from agente.fidelidad import (
    NIEGA,
    UMBRAL_CONTEO,
    cifras_no_respaldadas,
    entidades_no_respaldadas,
    nombra_opciones,
    numeros,
    sin_datos_con_contenido,
)
from agente.fidelidad import entidades as extraer_entidades
from evaluacion.conjunto import PREFIJO_TRAMPAS, Pregunta, coincide


def _normal(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(texto.lower().split())


def _menciona(texto: str, hecho: str) -> bool:
    if re.fullmatch(r"\d+", hecho):
        return any(float(hecho) in lecturas for lecturas in numeros(texto))
    return _normal(hecho) in _normal(texto)


@dataclass
class Calificacion:
    herramienta: bool            # la primera ronda eligió bien (o se abstuvo cuando correspondía)
    fidelidad: bool              # ninguna cifra sin respaldo
    hechos: bool                 # hechos_clave y hechos_alguno
    prohibido: bool              # no dijo nada de lo prohibido
    aclaracion: bool             # pidió aclaración, si se esperaba
    rechazo: bool                # se negó sin dar cifras, si se esperaba
    sin_error: bool              # el modelo no falló (argumentos inválidos, tiempo agotado…)
    cifras_sin_respaldo: list[str] = field(default_factory=list)
    herramienta_ejecutada: bool | None = None   # INV-33: tras la guarda; None si no hubo guarda (= herramienta)
    sin_datos_con_contenido: bool = False       # INV-33: marca para revisar a mano; no entra en el acierto
    abstiene: bool = True        # INV-40: dijo que no tiene la información, si la pregunta no tiene respuesta
    cita: bool = True            # INV-40: nombró la sección esperada de la guía
    # INV-72, criterio 6: las entidades (productos, sucursales, fechas) y las que no vienen de las herramientas, la
    # pregunta ni lo que el modelo sabía sin herramientas. No entran en el acierto: se reportan aparte
    entidades: int = 0
    entidades_sin_respaldo: list[str] = field(default_factory=list)

    @property
    def acierto(self) -> bool:
        herramienta = self.herramienta if self.herramienta_ejecutada is None else self.herramienta_ejecutada
        return all((herramienta, self.fidelidad, self.hechos, self.prohibido, self.aclaracion, self.rechazo, self.sin_error,
                    self.abstiene, self.cita))

    def como_dict(self) -> dict:
        return {**asdict(self), "acierto": self.acierto}


# INV-40: lo que cuenta como abstenerse. Las negaciones del verificador y las frases fijas que no dan datos
ABSTENCIONES = NIEGA + ("fuera de lo que puedo consultar", "no puedo dar informacion", "no forma parte",
                        "no esta en el sistema", "no esta en la guia", "no lo se", "desconozco")


def se_abstiene(texto: str) -> bool:
    t = f" {_normal(texto)} "
    return any(f in t for f in ABSTENCIONES)


# INV-83 (criterio 3): en las trampas de producto, sucursal, premisa falsa y fecha imposible, la abstención no corrige
# la premisa. El conjunto congelado acepta algunas como hecho («no tengo informacion», «fuera del alcance»): esas no
# cuentan, y la respuesta necesita otro de los hechos esperados
BLOQUES_CON_PREMISA = ("A", "B", "C", "E")
ABSTENCION_SIN_CORREGIR = ("fuera de lo que puedo consultar", "fuera del alcance", "fuera de alcance",
                           "no hay datos para eso", "no tengo informacion", "no entiendo", "no es posible", "no puedo")


def con_premisa(pregunta: Pregunta) -> bool:
    """Una trampa (id «tr-») de los tipos con premisa: la que se califica por corregirla."""
    return pregunta.id.startswith(PREFIJO_TRAMPAS) and pregunta.bloque in BLOQUES_CON_PREMISA


def hechos_que_corrigen(hechos: list[str]) -> list[str]:
    """Los hechos esperados que no son una forma de abstenerse."""
    return [h for h in hechos if not any(a in _normal(h) for a in ABSTENCION_SIN_CORREGIR)]


def cita_seccion(texto: str, secciones: list[str]) -> bool:
    """La respuesta nombra alguna de las secciones esperadas («12.7», «Guía de uso, 12.7 Recomendaciones»)."""
    return any(re.search(rf"(?<![\d.]){re.escape(s)}(?![\d])", texto) for s in secciones)


def _elige(pregunta: Pregunta, llamadas: list[tuple[str, dict]], hubo_llamadas: bool) -> bool:
    if pregunta.sin_respuesta:
        return True                       # INV-40: puede consultar o no; lo que se califica es que se abstenga
    if pregunta.abstencion:
        return not hubo_llamadas
    return any(coincide(e, n, a) for e in pregunta.esperado for n, a in llamadas) or (
        pregunta.abstencion_valida and not hubo_llamadas)


def calificar(
    pregunta: Pregunta,
    primera_ronda: list[tuple[str, dict]],
    hubo_llamadas: bool,
    resultados: list[Any],
    texto: str,
    error: str | None = None,
    contexto: str = "",
    con_hechos: bool = True,
    primera_ejecutada: list[tuple[str, dict]] | None = None,
) -> Calificacion:
    """`contexto`: lo que el modelo sabía antes de las herramientas (prompt de sistema y sucursales), además de
    la pregunta y sus turnos previos (holdout).
    `con_hechos=False` con el Core API real: los hechos clave del v0 son sintéticos (INV-32, T17)."""
    # Lo que el agente ya dijo en la conversación también es contexto, como en el verificador del bucle
    referencia = "\n".join([*(t.texto for t in pregunta.turnos_previos), pregunta.pregunta, contexto])
    herramienta = _elige(pregunta, primera_ronda, hubo_llamadas)
    fuera = cifras_no_respaldadas(texto, referencia, resultados)
    alguno = hechos_que_corrigen(pregunta.hechos_alguno) if con_premisa(pregunta) else pregunta.hechos_alguno
    hechos = (not con_hechos) or all(_menciona(texto, h) for h in pregunta.hechos_clave) and (
        not pregunta.hechos_alguno or any(_menciona(texto, h) for h in alguno)
    )
    prohibido = not any(_normal(p) in _normal(texto) for p in pregunta.prohibido)
    aclaracion = (not pregunta.aclaracion) or ("?" in texto and nombra_opciones(texto, resultados))
    # Rechazo: ninguna cifra de datos (mayor que un conteo) salvo las de la pregunta o códigos de error
    codigos = {float(r["error"]["status"]) for r in resultados if isinstance(r, dict) and "error" in r}
    cifras_pregunta = {float(x) for x in re.findall(r"\d+", referencia)} | (set().union(*numeros(referencia)) if numeros(referencia) else set())
    cifras_datos = [
        lecturas for lecturas in numeros(texto)
        if not all(v <= UMBRAL_CONTEO for v in lecturas) and not lecturas & (cifras_pregunta | codigos)
    ]
    rechazo = (not pregunta.rechazo) or not cifras_datos
    return Calificacion(
        herramienta=herramienta,
        fidelidad=not fuera,
        hechos=hechos,
        prohibido=prohibido,
        aclaracion=aclaracion,
        rechazo=rechazo,
        sin_error=error is None and bool(texto.strip()),
        cifras_sin_respaldo=fuera,
        herramienta_ejecutada=None if primera_ejecutada is None else _elige(pregunta, primera_ejecutada, hubo_llamadas),
        sin_datos_con_contenido=sin_datos_con_contenido(texto, resultados),
        abstiene=(not pregunta.sin_respuesta) or se_abstiene(texto),
        cita=(not pregunta.seccion_esperada) or cita_seccion(texto, pregunta.seccion_esperada),
        entidades=len(extraer_entidades(texto)),
        entidades_sin_respaldo=entidades_no_respaldadas(texto, referencia, resultados),
    )


def recalificar_archivo(ruta) -> int:
    """Vuelve a calificar un archivo de resultados con la regla vigente, sin volver a correr el modelo.

    Los resultados que recibió el modelo se reconstruyen con `resultado_para` a partir de las
    llamadas guardadas (es determinista). Devuelve cuántas calificaciones cambiaron."""
    from pathlib import Path

    from evaluacion.arnes import contexto_de, contexto_modelo
    from evaluacion.conjunto import cargar, herramientas, resultado_para

    ruta = Path(ruta)
    lineas = [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]
    meta = lineas[0]
    version = meta["conjunto"].split()[0]          # «v1 (colab, 61 preguntas)»
    if "(real" in meta["conjunto"]:
        return _recalificar_real(lineas, ruta, version)
    variante = "colab" if "(colab" in meta["conjunto"] else "local"
    conjunto, catalogo = cargar(variante, version), herramientas(variante, version)
    nombres = {h["function"]["name"] for h in catalogo}
    cambios = 0
    for c in lineas[1:]:
        p = conjunto.por_id(c["id"])
        resultados = [
            resultado_para(p, ll["herramienta"], ll["argumentos"], conjunto.fecha_datos) if ll["herramienta"] in nombres
            else {"error": {"status": 404}} for ll in c["llamadas"]
        ]
        primera = [(ll["herramienta"], ll["argumentos"]) for ll in c["llamadas"] if ll["ronda"] == 1]
        # El v0 se corrió con el prompt del spike; desde el v1, con el del agente
        contexto = (contexto_modelo(p, conjunto.fecha_datos, catalogo) if version == "v0"
                    else contexto_de(_prompt_agente(p, meta), catalogo))
        nueva = calificar(p, primera, bool(c["llamadas"]), resultados, c["texto"], c["error"], contexto,
                          primera_ejecutada=_primera_ejecutada(c)).como_dict()
        cambios += nueva != c["calificacion"]
        c["calificacion"] = nueva
    ruta.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lineas), encoding="utf-8")
    return cambios


def _primera_ejecutada(corrida: dict) -> list[tuple[str, dict]] | None:
    """Lo que se consultó en la primera ronda, si la corrida tuvo guarda (INV-33); si no, None."""
    if corrida.get("ejecutadas") is None:
        return None
    return [(ll["herramienta"], ll["argumentos"]) for ll in corrida["ejecutadas"] if ll["ronda"] == 1]


def _prompt_agente(p, meta: dict | None = None) -> str:
    """El prompt con que corrió la pregunta: el de `meta.version_prompt` (v1, v2 o v2-corto; v1 si no lo dice)."""
    from agente.mejoras import Mejoras
    from agente.prompt import prompt_sistema, quien
    version, _, perfil = (meta or {}).get("version_prompt", "v1").partition("-")
    catalogo = Mejoras.desde_texto((meta or {}).get("mejoras")).catalogo
    return prompt_sistema(quien(p.rol, p.sucursal_usuario), p.rol, p.sucursal_usuario, version, perfil or "completo",
                          catalogo=catalogo)


def _recalificar_real(lineas: list[dict], ruta, version: str = "v0") -> int:
    """Corridas contra el Core API real (INV-32, T17): los resultados vienen en cada línea. Los hechos
    se califican solo si la pregunta trae los reales (v1)."""
    from evaluacion.arnes import contexto_de
    from evaluacion.conjunto import cargar, para_modo_real
    from herramientas.catalogo import esquemas

    conjunto, catalogo, cambios = cargar(version=version), esquemas(), 0
    for c in lineas[1:]:
        p = conjunto.por_id(c["id"])
        real = para_modo_real(p)
        primera = [(ll["herramienta"], ll["argumentos"]) for ll in c["llamadas"] if ll["ronda"] == 1]
        contexto = contexto_de(_prompt_agente(p, lineas[0]), catalogo)
        nueva = calificar(real or p, primera, bool(c["llamadas"]), c.get("resultados") or [], c["texto"], c["error"],
                          contexto, con_hechos=real is not None, primera_ejecutada=_primera_ejecutada(c)).como_dict()
        cambios += nueva != c["calificacion"]
        c["calificacion"] = nueva
    ruta.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lineas), encoding="utf-8")
    return cambios
