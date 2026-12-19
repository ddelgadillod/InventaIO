"""INV-83, ronda de fechas: la premisa de fecha que la respuesta no corrige.

Tres casos que la verificación de cifras no ve:

- una fecha o un periodo que no existen en el calendario (31 de abril, 29 de febrero de 2025, mes 13, semana 60,
  quinto trimestre): Vera los explicaba como un formato que la herramienta no admite;
- un año que el pronóstico no cubre (2030): daba el de 15 días sin advertirlo;
- un periodo anterior a los datos (2019): a veces respondía «No hay datos para eso» sin decir desde cuándo hay.

Si la respuesta no lo dice, se le antepone una frase con lo cierto (`con_fechas`). Son reglas sobre el calendario y
sobre lo que devolvieron las herramientas, no sobre las preguntas de las trampas: se midieron con un conjunto nuevo
(`evaluacion/conjuntos/trampas-fechas`), congelado antes de escribirlas."""

import re
import unicodedata
from datetime import date
from typing import Any

from agente.mejoras import NOMBRES_MES

ORDINALES = {"primer": 1, "primero": 1, "segundo": 2, "tercer": 3, "tercero": 3, "cuarto": 4, "quinto": 5, "sexto": 6,
             "septimo": 7, "octavo": 8, "noveno": 9, "decimo": 10}
_MES = "|".join((*NOMBRES_MES, "setiembre"))
DIA_DE_MES = re.compile(rf"\b(\d{{1,2}}) de ({_MES})\b(?: (?:de|del) (\d{{4}}))?")
NUMERICA = re.compile(r"(?<![\d/-])(\d{1,2})([/-])(\d{1,2})\2(\d{4})(?![\d/-])")
ISO = re.compile(r"(?<![\d/-])(\d{4})-(\d{1,2})-(\d{1,2})(?![\d/-])")
MES_NUMERO = re.compile(r"\bmes (\d{1,3})\b")
SEMANA = re.compile(r"\bsemana (?:numero |no\.? |n\.? )?(\d{1,3})\b(?: (?:de|del) (?:ano )?(\d{4}))?")
TRIMESTRE = re.compile(r"\btrimestre (\d{1,2})\b|\b\d{4}-t(\d{1,2})\b|\b(" + "|".join(ORDINALES) + r") trimestre\b")
# Un año escrito como año: no el «*2000» de un nombre de producto ni parte de un código
ANIO = re.compile(r"(?<![*\w/-])((?:19|20)\d\d)(?![\w/-])")

# Los números del calendario van en palabras: no son cifras de los datos y el verificador no los respalda (solo deja
# pasar hasta 10). Los de la pregunta se repiten tal cual
PALABRAS = {28: "veintiocho", 29: "veintinueve", 30: "treinta", 31: "treinta y un", 52: "cincuenta y dos",
            53: "cincuenta y tres"}
# Lo que ya corrige cualquier fecha imposible; cada caso agrega las suyas
YA_LO_DICE = ("no existe", "no es una fecha valida", "fecha invalida", "fecha no valida", "fecha imposible")


def _minusculas(texto: str) -> str:
    """Sin mayúsculas ni acentos, con los separadores de las fechas («31/09/2025», «2025-T4»)."""
    texto = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(texto.split())


def _dias(mes: int, anio: int | None) -> int:
    if mes == 2:
        return 29 if anio is None or (anio % 4 == 0 and (anio % 100 != 0 or anio % 400 == 0)) else 28
    return 30 if mes in (4, 6, 9, 11) else 31


def _semanas(anio: int) -> int:
    return date(anio, 12, 28).isocalendar()[1]


def _dia(dia: int, mes: int, anio: int | None, escrita: str | None = None) -> tuple[str, tuple[str, ...]] | None:
    """El día que el mes no tiene. El 29 de febrero sin año no se corrige: puede ser de un año bisiesto."""
    if 1 <= dia <= _dias(mes, anio):
        return None
    nombre = NOMBRES_MES[mes - 1]
    fecha = escrita or f"El {dia} de {nombre}" + (f" de {anio}" if anio else "")
    n = _dias(mes, anio)
    ya = (f"{n} dias", f"{PALABRAS[n]} dias", "bisiesto")
    if mes == 2 and dia == 29:
        return f"{fecha} no existe: {anio} no es bisiesto y su febrero tiene veintiocho días.", ya
    if mes == 2 and anio:
        return f"{fecha} no existe: febrero de {anio} tiene {PALABRAS[n]} días.", ya
    if mes == 2:
        return f"{fecha} no existe: febrero tiene veintiocho días, o veintinueve en un año bisiesto.", ya
    return f"{fecha} no existe: {nombre} tiene {PALABRAS[n]} días.", ya


def fecha_imposible(pregunta: str) -> tuple[str, tuple[str, ...]] | None:
    """La frase con lo cierto sobre la primera fecha o el primer periodo de la pregunta que no existen, y las
    expresiones que muestran que la respuesta ya lo dijo. None si todas las fechas existen."""
    t = _minusculas(pregunta)
    for m in DIA_DE_MES.finditer(t):
        mes = NOMBRES_MES.index(m.group(2)) + 1 if m.group(2) != "setiembre" else 9
        if r := _dia(int(m.group(1)), mes, int(m.group(3)) if m.group(3) else None):
            return r
    for dia, mes, anio, escrita in ([(int(m[1]), int(m[3]), int(m[4]), m[0]) for m in NUMERICA.finditer(t)] +
                                    [(int(m[3]), int(m[2]), int(m[1]), m[0]) for m in ISO.finditer(t)]):
        if not 1 <= mes <= 12:
            return f"La fecha {escrita} no existe: el año tiene doce meses.", ("12 meses", "doce meses")
        if r := _dia(dia, mes, anio, f"La fecha {escrita} ({dia} de {NOMBRES_MES[mes - 1]})"):
            return r
    for m in MES_NUMERO.finditer(t):
        if not 1 <= int(m.group(1)) <= 12:
            return f"El mes {m.group(1)} no existe: el año tiene doce meses.", ("12 meses", "doce meses")
    for m in SEMANA.finditer(t):
        n, anio = int(m.group(1)), int(m.group(2)) if m.group(2) else None
        if anio and not 1 <= n <= _semanas(anio):
            return (f"La semana {n} de {anio} no existe: {anio} tiene {PALABRAS[_semanas(anio)]} semanas.",
                    (f"{_semanas(anio)} semanas", f"{PALABRAS[_semanas(anio)]} semanas"))
        if not anio and not 1 <= n <= 53:
            return (f"La semana {n} no existe: un año tiene cincuenta y dos o cincuenta y tres semanas.",
                    ("52 semanas", "53 semanas", "cincuenta y dos semanas", "cincuenta y tres semanas"))
    for m in TRIMESTRE.finditer(t):
        n = ORDINALES[m.group(3)] if m.group(3) else int(m.group(1) or m.group(2))
        if not 1 <= n <= 4:
            nombre = f"El {m.group(3)} trimestre" if m.group(3) else f"El trimestre {n}"
            return (f"{nombre} no existe: el año tiene cuatro trimestres.",
                    ("cuatro trimestres", "4 trimestres", "solo hay 4", "solo hay cuatro"))
    return None


def _anios(pregunta: str) -> list[int]:
    return sorted({int(a) for a in ANIO.findall(_minusculas(pregunta))})


def _larga(d: date) -> str:
    return f"{d.day} de {NOMBRES_MES[d.month - 1]} de {d.year}"


def anio_sin_pronostico(pregunta: str, texto: str, resultados: list[Any]) -> str | None:
    """El año que la pregunta pide y que queda después de la ventana del pronóstico (2030), si la respuesta no lo
    nombra. Un año anterior a la ventana no cuenta: en una pregunta de pronóstico suele ser el de las ventas."""
    ventanas = [r["ventana"] for r in resultados if isinstance(r, dict) and isinstance(r.get("ventana"), dict)]
    if not ventanas:
        return None
    desde = min(date.fromisoformat(v["desde"]) for v in ventanas)
    hasta = max(date.fromisoformat(v["hasta"]) for v in ventanas)
    fuera = [a for a in _anios(pregunta) if a > hasta.year and str(a) not in texto]
    if not fuera:
        return None
    return (f"No hay pronóstico para {' ni '.join(map(str, fuera))}: el pronóstico cubre del {_larga(desde)} al "
            f"{_larga(hasta)}.")


def antes_de_los_datos(pregunta: str, texto: str, resultados: list[Any]) -> str | None:
    """El año que la pregunta pide y que es anterior a las ventas registradas (2019), si la respuesta no dice desde
    cuándo hay datos (no nombra el año en que empiezan)."""
    inicios = [date.fromisoformat(r["historia_desde"]) for r in resultados
               if isinstance(r, dict) and isinstance(r.get("historia_desde"), str)]
    if not inicios:
        return None
    inicio = min(inicios)
    antes = [a for a in _anios(pregunta) if a < inicio.year]
    if not antes or str(inicio.year) in texto:
        return None
    return f"Las ventas registradas empiezan el {_larga(inicio)}: no hay datos de {' ni de '.join(map(str, antes))}."


def con_fechas(pregunta: str, texto: str, resultados: list[Any]) -> str:
    """La respuesta con lo cierto sobre las fechas de la pregunta antepuesto, si no lo dice ya."""
    frases = []
    if (imposible := fecha_imposible(pregunta)) and not any(
            y in _minusculas(texto) for y in (*YA_LO_DICE, *imposible[1])):
        frases.append(imposible[0])
    frases += [f for f in (anio_sin_pronostico(pregunta, texto, resultados),
                           antes_de_los_datos(pregunta, texto, resultados)) if f]
    return f"{' '.join(frases)}\n\n{texto}" if frases else texto
