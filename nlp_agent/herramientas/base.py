"""
Piezas comunes del catálogo (INV-32).

- `Herramienta`: nombre, descripción, parámetros en Pydantic (criterio 1, T12),
  los endpoints que llama (para la prueba de contrato, T13), su `etiqueta` y si
  es `lenta` (evento `tool`, T7) y `ejecutar`, que devuelve un `Resultado`.
- `validar`: argumentos tolerantes (criterio 13). Antes de validar se quitan los
  filtros vacíos que los modelos llenan («null», «todos»), se convierten las
  listas que llegan como texto JSON y los enums se comparan sin mayúsculas ni
  tildes («glorieta», «crítico»). Lo que no valida vuelve al modelo como un 422
  con lo que debe corregir.
- `Resultado`: lo que lee el modelo y, si hay filas para mostrar, el `data` del
  contrato v1 con las mismas filas (T5).
"""
import json
import types
from dataclasses import dataclass
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError

from herramientas.contexto import Contexto, normal

MAX_FILAS = 10
# Sin esto, los modelos llenan los filtros opcionales (sondeo del 17-oct, INV-30)
OMITIR = "Omítelo para no filtrar."
VACIOS = {"", "null", "none", "todos", "todas", "cualquiera", "cualquier"}


class ErrorArgumentos(Exception):
    pass


@dataclass
class Columna:
    clave: str
    titulo: str
    tipo: str = "texto"             # texto | cantidad | numero | fecha | semaforo | urgencia

    def como_dict(self) -> dict:
        return {"clave": self.clave, "titulo": self.titulo, "tipo": self.tipo}


@dataclass
class Resultado:
    para_modelo: dict
    data: dict | None = None
    fecha_dato: str | None = None


def tabla(titulo: str, columnas: list[Columna], filas: list[dict], total: int, forma: str = "tabla",
          tarjetas: list[dict] | None = None, grafico: dict | None = None) -> dict:
    """El cuerpo de `data` (contrato v1): las filas con solo las columnas declaradas. INV-40 (contrato v1.2): con
    `tarjetas` y `grafico`, opcionales, el chat los dibuja arriba de la tabla; un cliente viejo los ignora."""
    claves = [c.clave for c in columnas]
    cuerpo = {
        "forma": forma, "titulo": titulo, "columnas": [c.como_dict() for c in columnas],
        "filas": [{k: f.get(k) for k in claves} for f in filas], "total": total, "mostrando": len(filas),
    }
    if tarjetas:
        cuerpo["tarjetas"] = tarjetas
    # INV-79: una gráfica en la que todo es cero o falta no dice nada (se veía vacía): no se manda
    if grafico and any(v for punto in grafico.get("datos", []) for k, v in punto.items() if k != grafico["x"]):
        cuerpo["grafico"] = grafico
    return cuerpo


TONOS = ("neutro", "ok", "atencion", "critico")
TIPOS_GRAFICO = ("barras", "barras_h", "linea", "apiladas")


def tarjeta(etiqueta: str, valor: str, detalle: str | None = None, tono: str = "neutro") -> dict:
    """INV-40: una cifra destacada. El valor va ya formateado en es-CO, como en las filas."""
    if tono not in TONOS:
        raise ValueError(f"tono {tono!r}: usa uno de {TONOS}")
    return {"etiqueta": etiqueta, "valor": valor, **({"detalle": detalle} if detalle else {}), "tono": tono}


def grafico(tipo: str, x: str, series: list[tuple[str, str]], datos: list[dict], unidad: str = "",
            referencias: list[dict] | None = None) -> dict:
    """INV-40: una gráfica. `datos` lleva números (no texto) para dibujar; `series`, (clave, etiqueta) de cada una;
    `unidad`: «$», «unidades» o «kg»; `referencias`: líneas horizontales ({valor, etiqueta})."""
    if tipo not in TIPOS_GRAFICO:
        raise ValueError(f"tipo {tipo!r}: usa uno de {TIPOS_GRAFICO}")
    claves = [x, *(c for c, _ in series)]
    return {"tipo": tipo, "x": x, "series": [{"clave": c, "etiqueta": e} for c, e in series],
            "datos": [{k: d.get(k) for k in claves} for d in datos], "unidad": unidad,
            **({"referencias": referencias} if referencias else {})}


def _sin_none(anotacion):
    if get_origin(anotacion) in (Union, types.UnionType):
        return next(a for a in get_args(anotacion) if a is not type(None))
    return anotacion


def _opciones(anotacion) -> tuple | None:
    base = _sin_none(anotacion)
    return get_args(base) if get_origin(base) is Literal else None


def esquema_parametros(modelo: type[BaseModel]) -> dict:
    """JSON Schema compacto, como el del catálogo v0 que midió el spike: sin títulos ni anyOf."""
    propiedades, requeridos = {}, []
    for nombre, campo in modelo.model_fields.items():
        base = _sin_none(campo.annotation)
        opciones = _opciones(campo.annotation)
        prop: dict[str, Any] = {"type": {int: "integer", bool: "boolean"}.get(base, "string")}
        if opciones:
            prop["enum"] = list(opciones)
        descripcion = campo.description or ""
        if campo.is_required():
            requeridos.append(nombre)
        else:
            descripcion = f"{descripcion} {OMITIR}".strip()
        if descripcion:
            prop["description"] = descripcion
        propiedades[nombre] = prop
    return {"type": "object", "properties": propiedades, "required": requeridos}


def _tolerante(modelo: type[BaseModel], argumentos: dict) -> dict:
    limpios = {}
    for clave, valor in argumentos.items():
        if isinstance(valor, str):
            texto = valor.strip()
            if texto.lower() in VACIOS:
                continue
            if texto[:1] in "[{":
                try:
                    valor = json.loads(texto)
                except json.JSONDecodeError:
                    pass
        if isinstance(valor, list) and len(valor) == 1:
            valor = valor[0]
        if valor is None or valor == []:
            continue
        campo = modelo.model_fields.get(clave)
        opciones = _opciones(campo.annotation) if campo else None
        if opciones and isinstance(valor, str):
            valor = next((o for o in opciones if normal(o).replace(" ", "") == normal(valor).replace(" ", "")), valor)
        limpios[clave] = valor
    return limpios


# INV-83: con «Corrígelos o responde sin esta herramienta», ante «la sucursal NORTE» el modelo respondía sin la
# herramienta con la frase de fuera de alcance, en vez de decir que NORTE no está entre las sucursales
PREMISA_VALOR = ("Si la pregunta da por cierto un valor que no está entre los válidos, dilo y nombra los válidos: no "
                 "respondas con la frase de fuera de alcance.")


def _explicar(exc: ValidationError) -> str:
    partes, cerrado = [], False
    for e in exc.errors():
        campo = ".".join(str(x) for x in e["loc"]) or "argumentos"
        if e["type"] == "missing":
            partes.append(f"falta «{campo}»")
        elif e["type"] == "literal_error":
            cerrado = True
            partes.append(f"«{campo}» no admite {e['input']!r}: no es uno de sus valores; válidos: {e['ctx']['expected']}")
        else:
            partes.append(f"«{campo}»: {e['msg']}")
    cierre = f"Corrígelos. {PREMISA_VALOR}" if cerrado else "Corrígelos o responde sin esta herramienta."
    return "Argumentos inválidos: " + "; ".join(partes) + ". " + cierre


class Herramienta:
    nombre: str
    descripcion: str
    Parametros: type[BaseModel]
    # (método, ruta del OpenAPI, parámetros o campos que envía): prueba de contrato (T13)
    endpoints: tuple[tuple[str, str, frozenset[str]], ...] = ()

    def esquema(self) -> dict:
        return {"type": "function", "function": {
            "name": self.nombre, "description": self.descripcion, "parameters": esquema_parametros(self.Parametros)}}

    def validar(self, argumentos: dict) -> BaseModel:
        limpios = _tolerante(self.Parametros, argumentos)
        # INV-33: un argumento que no existe se rechaza (antes se ignoraba y el modelo creía haber filtrado)
        if desconocidos := [c for c in limpios if c not in self.Parametros.model_fields]:
            validos = ", ".join(self.Parametros.model_fields) or "ninguno"
            verbo = "no existe" if len(desconocidos) == 1 else "no existen"
            raise ErrorArgumentos(f"Argumentos inválidos: {', '.join(f'«{c}»' for c in desconocidos)} {verbo} en "
                                  f"{self.nombre}; válidos: {validos}. Corrígelos o responde sin esta herramienta.")
        try:
            return self.Parametros.model_validate(limpios)
        except ValidationError as exc:
            raise ErrorArgumentos(_explicar(exc)) from exc

    def etiqueta(self, p: BaseModel) -> str:
        """Texto del evento `tool`: solo con valores ya validados (enums), nunca con texto libre."""
        return self.titulo_base

    def lenta(self, p: BaseModel) -> bool:
        return False

    titulo_base = ""

    async def ejecutar(self, ctx: Contexto, p: BaseModel) -> Resultado:
        raise NotImplementedError
