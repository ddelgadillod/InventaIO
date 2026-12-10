"""
InventAI/o — Validador de la entrada de la máquina de tareas (INV-69, la Lambda del plan de MLOps).

Revisa los cuatro archivos de s3://<bucket de las tareas>/entrada/ apenas llegan, antes de que la máquina de tareas los
use el lunes:
  - entrada.json: JSON con inventario_fecha (AAAA-MM-DD) y, si viene, la referencia;
  - sucursales.csv: las columnas terminal_pos y sucursal, sin terminales vacíos ni repetidos;
  - inventario.xlsx: un libro de Excel con la hoja «Hoja1» y, en su fila 4, Referencia, Detalle, Bodega y Cantidad
    (lo que lee etl_real/construir_fact_inventario_real.py);
  - ventas.csv: las columnas que usa etl_real, cada fila con todas sus columnas, fechas legibles y montos numéricos.

Son errores lo que haría fallar el ETL o lo dejaría con datos equivocados; son avisos lo que el ETL descarta solo
(filas sin producto, fecha o sucursal) o lo que conviene revisar (ventas posteriores a la foto del inventario,
terminales sin sucursal). También calcula la huella de la entrada, la misma de scripts/tareas/corrida.sh, para
cruzar este resultado con el de la corrida.

Solo usa la biblioteca estándar (y boto3, que trae el entorno de Lambda): corre en Lambda (python3.13, fuera de la
VPC, sin NAT) y en local, sobre una carpeta, para probarlo:
    python scripts/tareas/validar_entrada.py ~/entrada-tareas
Sale con 0 si la entrada es válida y con 1 si tiene errores.

En Lambda (infra/produccion/validador.tf) lo dispara cada archivo que llega a entrada/. Valida una sola vez, cuando
ya están los cuatro y el evento es del último que llegó. Deja el resultado en validacion/<fecha>.json y
validacion/ultima.json del mismo bucket, y lo avisa por correo al tema de los avisos.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import unquote_plus

ARCHIVOS = ("ventas.csv", "sucursales.csv", "inventario.xlsx", "entrada.json")
# Los de la huella, en el orden de corrida.sh: sha256sum ventas.csv sucursales.csv inventario.xlsx | sha256sum
ARCHIVOS_HUELLA = ("ventas.csv", "sucursales.csv", "inventario.xlsx")

# Las columnas de ventas_tidy que usa etl_real (construir_fact_ventas.py, montos.py y las dimensiones)
COLUMNAS_VENTAS = (
    "archivo_origen", "codigo_producto", "nombre_producto", "terminal_pos", "sucursal",
    "fecha_venta", "fecha_reporte", "cantidad", "valor_venta", "costo", "valor_iva",
)
MONTOS_VENTAS = ("cantidad", "valor_venta", "costo", "valor_iva")
COLUMNAS_SUCURSALES = ("terminal_pos", "sucursal")
HOJA_INVENTARIO = "Hoja1"
FILA_ENCABEZADO_INVENTARIO = 4          # header=3 de pandas
COLUMNAS_INVENTARIO = ("Referencia", "Detalle", "Bodega", "Cantidad")
FECHA_MINIMA = date(2020, 1, 1)
TROZO = 1 << 20

NS_XLSX = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


class Resultado:
    def __init__(self) -> None:
        self.errores: list[str] = []
        self.avisos: list[str] = []
        self.datos: dict = {}

    def error(self, texto: str) -> None:
        self.errores.append(texto)

    def aviso(self, texto: str) -> None:
        self.avisos.append(texto)

    def como_dict(self) -> dict:
        return {"estado": "errores" if self.errores else "valida", "errores": self.errores,
                "avisos": self.avisos, "datos": self.datos}


# ── Lectura por trozos, con su sha256 ───────────────

def lineas_con_hash(trozos: Iterable[bytes], h) -> Iterator[str]:
    """Las líneas de un archivo que llega por trozos, sin el fin de línea ni el BOM, y su sha256 en h."""
    resto = b""
    primera = True
    for trozo in trozos:
        h.update(trozo)
        partes = (resto + trozo).split(b"\n")
        resto = partes.pop()
        for parte in partes:
            linea = parte.decode("utf-8").rstrip("\r")
            if primera:
                linea, primera = linea.lstrip("﻿"), False
            yield linea
    if resto:
        linea = resto.decode("utf-8").rstrip("\r")
        yield linea.lstrip("﻿") if primera else linea


# ── Cada archivo ────────────────────────────────────

def validar_manifiesto(contenido: bytes, r: Resultado) -> date | None:
    try:
        datos = json.loads(contenido)
    except ValueError as e:
        r.error(f"entrada.json no es JSON válido: {e}")
        return None
    if not isinstance(datos, dict):
        r.error("entrada.json debe ser un objeto JSON")
        return None
    try:
        corte = date.fromisoformat(str(datos.get("inventario_fecha", "")))
    except ValueError:
        r.error("entrada.json no trae inventario_fecha con la forma AAAA-MM-DD")
        return None
    r.datos["inventario_fecha"] = corte.isoformat()
    if datos.get("referencia") is not None:
        r.datos["referencia"] = str(datos["referencia"])
    return corte


def validar_sucursales(lineas: Iterable[str], r: Resultado) -> set[str]:
    lector = csv.reader(lineas)
    encabezado = next(lector, None)
    if not encabezado:
        r.error("sucursales.csv está vacío")
        return set()
    faltan = [c for c in COLUMNAS_SUCURSALES if c not in encabezado]
    if faltan:
        r.error(f"a sucursales.csv le faltan las columnas {', '.join(faltan)}")
        return set()
    i_term, i_suc = encabezado.index("terminal_pos"), encabezado.index("sucursal")
    terminales: set[str] = set()
    repetidos, vacios = set(), 0
    for fila in lector:
        if not any(fila):
            continue
        terminal = fila[i_term].strip() if len(fila) > i_term else ""
        sucursal = fila[i_suc].strip() if len(fila) > i_suc else ""
        if not terminal or not sucursal:
            vacios += 1
            continue
        if terminal in terminales:
            repetidos.add(terminal)
        terminales.add(terminal)
    if not terminales:
        r.error("sucursales.csv no trae ningún terminal con su sucursal")
    if vacios:
        r.error(f"sucursales.csv tiene {vacios} fila(s) sin terminal o sin sucursal")
    if repetidos:
        r.error(f"sucursales.csv repite {len(repetidos)} terminal(es)")
    r.datos["terminales"] = len(terminales)
    return terminales


def _texto_celda(celda: ET.Element, compartidos: list[str]) -> str:
    tipo = celda.get("t")
    if tipo == "inlineStr":
        return "".join(t.text or "" for t in celda.iter(f"{{{NS_XLSX['m']}}}t"))
    valor = celda.find("m:v", NS_XLSX)
    if valor is None or valor.text is None:
        return ""
    if tipo == "s":
        indice = int(valor.text)
        return compartidos[indice] if 0 <= indice < len(compartidos) else ""
    return valor.text


def validar_inventario(contenido: bytes, r: Resultado) -> None:
    try:
        libro = zipfile.ZipFile(io.BytesIO(contenido))
        nombres = set(libro.namelist())
        workbook = ET.fromstring(libro.read("xl/workbook.xml"))
        rels = ET.fromstring(libro.read("xl/_rels/workbook.xml.rels"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError):
        r.error("inventario.xlsx no es un libro de Excel (.xlsx) legible")
        return
    hojas = {h.get("name"): h.get(REL_ID) for h in workbook.iterfind("m:sheets/m:sheet", NS_XLSX)}
    if HOJA_INVENTARIO not in hojas:
        r.error(f"inventario.xlsx no tiene la hoja «{HOJA_INVENTARIO}» (tiene: {', '.join(map(str, hojas)) or 'ninguna'})")
        return
    destino = next((rel.get("Target") for rel in rels if rel.get("Id") == hojas[HOJA_INVENTARIO]), "")
    ruta = destino.lstrip("/") if destino.startswith("/") else f"xl/{destino}"
    if ruta not in nombres:
        r.error(f"inventario.xlsx no trae el contenido de la hoja «{HOJA_INVENTARIO}»")
        return
    compartidos: list[str] = []
    if "xl/sharedStrings.xml" in nombres:
        raiz = ET.fromstring(libro.read("xl/sharedStrings.xml"))
        compartidos = ["".join(t.text or "" for t in si.iter(f"{{{NS_XLSX['m']}}}t"))
                       for si in raiz.iterfind("m:si", NS_XLSX)]
    encabezado: list[str] = []
    filas_datos = 0
    for _, elemento in ET.iterparse(libro.open(ruta)):
        if elemento.tag != f"{{{NS_XLSX['m']}}}row":
            continue
        numero = int(elemento.get("r", "0"))
        if numero == FILA_ENCABEZADO_INVENTARIO:
            encabezado = [_texto_celda(c, compartidos).strip() for c in elemento.iterfind("m:c", NS_XLSX)]
        elif numero > FILA_ENCABEZADO_INVENTARIO and any(
                _texto_celda(c, compartidos).strip() for c in elemento.iterfind("m:c", NS_XLSX)):
            filas_datos += 1
        elemento.clear()
    faltan = [c for c in COLUMNAS_INVENTARIO if c not in encabezado]
    if faltan:
        r.error(f"la fila {FILA_ENCABEZADO_INVENTARIO} de «{HOJA_INVENTARIO}» no trae las columnas {', '.join(faltan)}")
    if not filas_datos:
        r.error("inventario.xlsx no trae filas debajo del encabezado")
    r.datos["inventario_filas"] = filas_datos


def validar_ventas(lineas: Iterable[str], r: Resultado, corte: date | None, terminales: set[str]) -> None:
    lector = csv.reader(lineas)
    encabezado = next(lector, None)
    if not encabezado:
        r.error("ventas.csv está vacío")
        return
    faltan = [c for c in COLUMNAS_VENTAS if c not in encabezado]
    if faltan:
        r.error(f"a ventas.csv le faltan las columnas {', '.join(faltan)}")
        return
    ancho = len(encabezado)
    i = {c: encabezado.index(c) for c in COLUMNAS_VENTAS}
    i_montos = [i[c] for c in MONTOS_VENTAS]
    fechas: dict[str, date | None] = {}
    filas = malformadas = incompletas = ilegibles = no_numericas = posteriores = 0
    minima = maxima = None
    productos: set[str] = set()
    sucursales: set[str] = set()
    terminales_vistas: set[str] = set()
    for fila in lector:
        filas += 1
        if len(fila) != ancho:
            malformadas += 1
            continue
        codigo, sucursal = fila[i["codigo_producto"]], fila[i["sucursal"]]
        texto_fecha = fila[i["fecha_venta"]] or fila[i["fecha_reporte"]]
        if fila[i["terminal_pos"]]:
            terminales_vistas.add(fila[i["terminal_pos"]])
        for j in i_montos:
            if fila[j]:
                try:
                    float(fila[j])
                except ValueError:
                    no_numericas += 1
                    break
        if not codigo or not texto_fecha or not sucursal:
            incompletas += 1
            continue
        if texto_fecha not in fechas:
            try:
                fechas[texto_fecha] = date.fromisoformat(texto_fecha[:10])
            except ValueError:
                fechas[texto_fecha] = None
        fecha = fechas[texto_fecha]
        if fecha is None:
            ilegibles += 1
            continue
        minima = fecha if minima is None or fecha < minima else minima
        maxima = fecha if maxima is None or fecha > maxima else maxima
        if corte and fecha > corte:
            posteriores += 1
        productos.add(codigo)
        sucursales.add(sucursal)

    r.datos.update({"ventas_filas": filas, "ventas_desde": minima.isoformat() if minima else None,
                    "ventas_hasta": maxima.isoformat() if maxima else None, "productos": len(productos),
                    "sucursales": len(sucursales)})
    if not filas:
        r.error("ventas.csv no trae filas")
    if malformadas:
        r.error(f"ventas.csv tiene {malformadas} fila(s) sin las {ancho} columnas del encabezado")
    if ilegibles:
        r.error(f"ventas.csv tiene {ilegibles} fila(s) con una fecha que no es AAAA-MM-DD")
    if no_numericas:
        r.error(f"ventas.csv tiene {no_numericas} fila(s) con una cantidad o un monto que no es un número")
    if incompletas:
        r.aviso(f"{incompletas} fila(s) de ventas sin producto, fecha o sucursal: el ETL las descarta")
    if minima and minima < FECHA_MINIMA:
        r.aviso(f"hay ventas desde {minima.isoformat()}, antes de {FECHA_MINIMA.isoformat()}")
    if posteriores:
        r.aviso(f"{posteriores} fila(s) de ventas son posteriores a la foto del inventario ({corte.isoformat()})")
    sin_sucursal = terminales_vistas - terminales if terminales else set()
    if sin_sucursal:
        r.aviso(f"{len(sin_sucursal)} terminal(es) de las ventas no están en sucursales.csv")


# ── Los cuatro juntos ───────────────────────────────

def validar(leer: Callable[[str], bytes], trozos: Callable[[str], Iterable[bytes]]) -> dict:
    """leer(nombre) da un archivo pequeño completo; trozos(nombre) da uno grande por partes."""
    inicio = time.monotonic()
    r = Resultado()
    hashes: dict[str, str] = {}

    corte = validar_manifiesto(leer("entrada.json"), r)

    h = hashlib.sha256()
    terminales = validar_sucursales(lineas_con_hash(trozos("sucursales.csv"), h), r)
    hashes["sucursales.csv"] = h.hexdigest()

    contenido = leer("inventario.xlsx")
    hashes["inventario.xlsx"] = hashlib.sha256(contenido).hexdigest()
    validar_inventario(contenido, r)

    h = hashlib.sha256()
    lineas = lineas_con_hash(trozos("ventas.csv"), h)
    validar_ventas(lineas, r, corte, terminales)
    for _ in lineas:            # si se detuvo en el encabezado, el resto igual entra en la suma
        pass
    hashes["ventas.csv"] = h.hexdigest()

    sumas = "".join(f"{hashes[n]}  {n}\n" for n in ARCHIVOS_HUELLA)
    r.datos["huella"] = hashlib.sha256(sumas.encode()).hexdigest()[:12]
    r.datos["segundos"] = round(time.monotonic() - inicio, 1)
    return r.como_dict()


def resumen_texto(resultado: dict) -> str:
    d = resultado["datos"]
    lineas = [
        "Entrada de las tareas: " + ("válida" if resultado["estado"] == "valida" else "CON ERRORES"),
        f"Inventario al {d.get('inventario_fecha', '-')}; referencia {d.get('referencia', '-')}; huella {d.get('huella', '-')}",
        f"Ventas: {d.get('ventas_filas', '-')} filas, de {d.get('ventas_desde', '-')} a {d.get('ventas_hasta', '-')}; "
        f"{d.get('productos', '-')} productos y {d.get('sucursales', '-')} sucursales",
        f"Sucursales: {d.get('terminales', '-')} terminales · inventario: {d.get('inventario_filas', '-')} filas",
    ]
    lineas += [f"ERROR: {e}" for e in resultado["errores"]]
    lineas += [f"Aviso: {a}" for a in resultado["avisos"]]
    lineas.append(f"Validada en {d.get('segundos', '-')} s.")
    return "\n".join(lineas)


# ── En Lambda ───────────────────────────────────────

def manejador(evento: dict, contexto=None) -> dict:
    import boto3

    registros = evento.get("Records") or []
    if not registros:
        return {"estado": "sin evento"}
    bucket = registros[0]["s3"]["bucket"]["name"]
    clave = unquote_plus(registros[0]["s3"]["object"]["key"])
    if clave.endswith("/"):
        return {"estado": "carpeta"}

    s3 = boto3.client("s3")
    objetos = {o["Key"].removeprefix("entrada/"): o
               for o in s3.list_objects_v2(Bucket=bucket, Prefix="entrada/").get("Contents", [])}
    faltan = [n for n in ARCHIVOS if n not in objetos]
    if faltan:
        print(f"Esperando: faltan {', '.join(faltan)}")
        return {"estado": "esperando", "faltan": faltan}
    # Valida una sola vez: el evento del último de los cuatro que llegó
    ultimo = max(ARCHIVOS, key=lambda n: objetos[n]["LastModified"])
    if clave != f"entrada/{ultimo}":
        print(f"{clave} no es el último en llegar ({ultimo}): lo valida ese evento")
        return {"estado": "lo valida otro evento"}

    def leer(nombre: str) -> bytes:
        return s3.get_object(Bucket=bucket, Key=f"entrada/{nombre}")["Body"].read()

    def trozos(nombre: str) -> Iterable[bytes]:
        return s3.get_object(Bucket=bucket, Key=f"entrada/{nombre}")["Body"].iter_chunks(TROZO)

    resultado = validar(leer, trozos)
    fecha = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    resultado["fecha"] = fecha
    resultado["archivos"] = {n: {"tamano": objetos[n]["Size"], "etag": objetos[n]["ETag"].strip('"')} for n in ARCHIVOS}
    cuerpo = json.dumps(resultado, ensure_ascii=False, indent=2).encode()
    for destino in (f"validacion/{fecha}.json", "validacion/ultima.json"):
        s3.put_object(Bucket=bucket, Key=destino, Body=cuerpo, ContentType="application/json")
    texto = resumen_texto(resultado)
    print(texto)
    if os.environ.get("TEMA"):
        # El asunto de SNS solo acepta ASCII
        asunto = "InventAI/o: entrada validada" if resultado["estado"] == "valida" else "InventAI/o: entrada con errores"
        boto3.client("sns").publish(TopicArn=os.environ["TEMA"], Subject=asunto,
                                    Message=f"{texto}\nDetalle en validacion/{fecha}.json del bucket de las tareas.")
    return {"estado": resultado["estado"], "fecha": fecha}


# ── En local ────────────────────────────────────────

def main(argv: list[str]) -> int:
    if len(argv) != 2 or not Path(argv[1]).is_dir():
        print("uso: python validar_entrada.py <carpeta con los cuatro archivos>", file=sys.stderr)
        return 2
    carpeta = Path(argv[1])
    faltan = [n for n in ARCHIVOS if not (carpeta / n).is_file()]
    if faltan:
        print(f"Faltan {', '.join(faltan)} en {carpeta}", file=sys.stderr)
        return 1

    def trozos(nombre: str) -> Iterator[bytes]:
        with open(carpeta / nombre, "rb") as f:
            while trozo := f.read(TROZO):
                yield trozo

    resultado = validar(lambda n: (carpeta / n).read_bytes(), trozos)
    print(resumen_texto(resultado))
    return 0 if resultado["estado"] == "valida" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
