"""Pruebas del validador de la entrada (scripts/tareas/validar_entrada.py), con datos inventados.

    python -m pytest scripts/tareas/test_validar_entrada.py -q
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import types
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import validar_entrada as v  # noqa: E402

ENCABEZADO_VENTAS = ("archivo_origen,formato_detectado,codigo_producto,nombre_producto,terminal_pos,sucursal,"
                     "fecha_reporte,fecha_venta,cantidad,valor_venta,costo,valor_iva")


def fila(codigo="P1", nombre="ARROZ X 500", terminal="T1", sucursal="NORTE", fecha="2026-01-05",
         cantidad="2", valor="5000", costo="4000", iva="0"):
    return f"enero.xlsx,A,{codigo},\"{nombre}\",{terminal},{sucursal},{fecha},{fecha},{cantidad},{valor},{costo},{iva}"


def xlsx(hoja="Hoja1", encabezado=("Referencia", "Detalle", "Unidad", "Bodega", "Cantidad"), filas=2) -> bytes:
    textos = list(encabezado) + ["ARROZ", "B1"]
    compartidos = "".join(f"<si><t>{t}</t></si>" for t in textos)
    celdas = "".join(f'<c r="{chr(65 + k)}4" t="s"><v>{k}</v></c>' for k in range(len(encabezado)))
    datos = "".join(f'<row r="{5 + n}"><c r="A{5 + n}"><v>{100 + n}</v></c>'
                    f'<c r="B{5 + n}" t="s"><v>{len(encabezado)}</v></c><c r="E{5 + n}"><v>3</v></c></row>'
                    for n in range(filas))
    m = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    r = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {m} {r}><sheets><sheet name="{hoja}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f"<sst {m}>{compartidos}</sst>")
        z.writestr("xl/worksheets/sheet1.xml",
                   f'<worksheet {m}><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>INVENTARIO</t></is></c></row>'
                   f'<row r="4">{celdas}</row>{datos}</sheetData></worksheet>')
    return buf.getvalue()


def archivos(ventas=None, sucursales="terminal_pos,ubicacion_cruda_referencia,sucursal\nT1,POS 1,NORTE\n",
             inventario=None, manifiesto=None) -> dict[str, bytes]:
    if ventas is None:
        ventas = "﻿" + ENCABEZADO_VENTAS + "\n" + fila() + "\n" + fila(codigo="P2", fecha="2026-02-01") + "\n"
    return {
        "ventas.csv": ventas.encode(),
        "sucursales.csv": sucursales.encode(),
        "inventario.xlsx": inventario if inventario is not None else xlsx(),
        "entrada.json": (manifiesto or json.dumps({"inventario_fecha": "2026-03-31", "referencia": "dw-prueba"})).encode(),
    }


def validar(contenidos: dict[str, bytes], trozo: int = 7) -> dict:
    def trozos(nombre):
        datos = contenidos[nombre]
        return (datos[k:k + trozo] for k in range(0, len(datos), trozo))
    return v.validar(lambda n: contenidos[n], trozos)


def test_entrada_valida_y_su_huella_es_la_de_corrida():
    contenidos = archivos()
    r = validar(contenidos)
    assert r["estado"] == "valida", r
    assert r["errores"] == [] and r["avisos"] == []
    assert r["datos"]["ventas_filas"] == 2
    assert (r["datos"]["ventas_desde"], r["datos"]["ventas_hasta"]) == ("2026-01-05", "2026-02-01")
    assert r["datos"]["inventario_filas"] == 2 and r["datos"]["terminales"] == 1
    sumas = "".join(f"{hashlib.sha256(contenidos[n]).hexdigest()}  {n}\n" for n in v.ARCHIVOS_HUELLA)
    assert r["datos"]["huella"] == hashlib.sha256(sumas.encode()).hexdigest()[:12]


def test_lineas_con_hash_parte_bien_los_trozos():
    datos = "﻿a,b\r\nc,d\ne,f".encode()
    h = hashlib.sha256()
    lineas = list(v.lineas_con_hash((datos[k:k + 3] for k in range(0, len(datos), 3)), h))
    assert lineas == ["a,b", "c,d", "e,f"]
    assert h.hexdigest() == hashlib.sha256(datos).hexdigest()


def test_faltan_columnas_de_ventas():
    r = validar(archivos(ventas="codigo_producto,fecha_venta\nP1,2026-01-05\n"))
    assert r["estado"] == "errores"
    assert any("le faltan las columnas" in e for e in r["errores"])


@pytest.mark.parametrize("mala,esperado", [
    (fila(fecha="05/01/2026"), "fecha que no es AAAA-MM-DD"),
    (fila(cantidad="dos"), "no es un número"),
    (fila() + ",extra", "sin las 12 columnas"),
])
def test_filas_malas_de_ventas_son_errores(mala, esperado):
    r = validar(archivos(ventas=ENCABEZADO_VENTAS + "\n" + fila() + "\n" + mala + "\n"))
    assert r["estado"] == "errores"
    assert any(esperado in e for e in r["errores"]), r["errores"]


def test_lo_que_el_etl_descarta_solo_es_aviso():
    ventas = "\n".join([ENCABEZADO_VENTAS, fila(), fila(codigo=""), fila(fecha="2026-05-01"), fila(terminal="T9")]) + "\n"
    r = validar(archivos(ventas=ventas))
    assert r["estado"] == "valida", r["errores"]
    assert any("sin producto, fecha o sucursal" in a for a in r["avisos"])
    assert any("posteriores a la foto del inventario" in a for a in r["avisos"])
    assert any("no están en sucursales.csv" in a for a in r["avisos"])


@pytest.mark.parametrize("inventario,esperado", [
    (b"no es un zip", "no es un libro de Excel"),
    (xlsx(hoja="Inventario"), "no tiene la hoja"),
    (xlsx(encabezado=("Referencia", "Detalle", "Bodega")), "no trae las columnas Cantidad"),
    (xlsx(filas=0), "no trae filas"),
])
def test_inventario_con_problemas(inventario, esperado):
    r = validar(archivos(inventario=inventario))
    assert r["estado"] == "errores"
    assert any(esperado in e for e in r["errores"]), r["errores"]


@pytest.mark.parametrize("manifiesto", ['{"inventario_fecha": "30-09-2026"}', "no es json", "[1, 2]"])
def test_manifiesto_invalido(manifiesto):
    assert validar(archivos(manifiesto=manifiesto))["estado"] == "errores"


def test_sucursales_con_terminal_repetido():
    r = validar(archivos(sucursales="terminal_pos,sucursal\nT1,NORTE\nT1,SUR\n"))
    assert any("repite 1 terminal" in e for e in r["errores"])


# ── El manejador de Lambda, con un S3 y un SNS simulados ──

class Cuerpo:
    def __init__(self, datos: bytes):
        self.datos = datos

    def read(self):
        return self.datos

    def iter_chunks(self, tamano):
        return (self.datos[k:k + tamano] for k in range(0, len(self.datos), tamano))


class S3Falso:
    def __init__(self, contenidos: dict[str, bytes], ultimo: str):
        base = datetime(2026, 12, 10, tzinfo=UTC)
        self.objetos = {f"entrada/{n}": (d, base + timedelta(seconds=10 if n == ultimo else 0))
                        for n, d in contenidos.items()}
        self.escritos: dict[str, bytes] = {}

    def list_objects_v2(self, Bucket, Prefix):
        return {"Contents": [{"Key": k, "LastModified": t, "Size": len(d), "ETag": '"e"'}
                             for k, (d, t) in self.objetos.items() if k.startswith(Prefix)]}

    def get_object(self, Bucket, Key):
        return {"Body": Cuerpo(self.objetos[Key][0])}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.escritos[Key] = Body


@pytest.fixture
def aws(monkeypatch):
    estado = {"publicados": []}

    class Sns:
        def publish(self, **kwargs):
            estado["publicados"].append(kwargs)

    def client(nombre):
        return estado["s3"] if nombre == "s3" else Sns()

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=client))
    monkeypatch.setenv("TEMA", "arn:aws:sns:us-east-2:000000000000:avisos")
    return estado


def evento(clave):
    return {"Records": [{"s3": {"bucket": {"name": "tareas"}, "object": {"key": clave}}}]}


def test_manejador_espera_los_cuatro(aws):
    contenidos = archivos()
    del contenidos["ventas.csv"]
    aws["s3"] = S3Falso(contenidos, "entrada.json")
    assert v.manejador(evento("entrada/entrada.json"))["estado"] == "esperando"
    assert aws["publicados"] == []


def test_manejador_valida_solo_con_el_ultimo(aws):
    aws["s3"] = S3Falso(archivos(), ultimo="ventas.csv")
    assert v.manejador(evento("entrada/entrada.json"))["estado"] == "lo valida otro evento"
    assert v.manejador(evento("entrada/"))["estado"] == "carpeta"
    salida = v.manejador(evento("entrada/ventas.csv"))
    assert salida["estado"] == "valida"
    assert set(aws["s3"].escritos) == {f"validacion/{salida['fecha']}.json", "validacion/ultima.json"}
    assert json.loads(aws["s3"].escritos["validacion/ultima.json"])["estado"] == "valida"
    (aviso,) = aws["publicados"]
    assert aviso["Subject"].isascii() and aviso["Subject"] == "InventAI/o: entrada validada"
    assert "huella" in aviso["Message"]
