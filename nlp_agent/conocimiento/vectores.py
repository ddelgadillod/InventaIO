"""
Los vectores del corpus para la búsqueda híbrida (INV-72, docs/INV-72-rag-hibrido.md, sección 3.2).

    cd nlp_agent
    AWS_PROFILE=inventaio-spike python -m conocimiento.vectores generar      # con Titan, en local
    python -m conocimiento.vectores comprobar                                # que coincidan con el corpus (CI)

Se generan en local y se versionan en vectores.json: el CI no tiene credenciales de AWS. Cada vector va con la
huella del texto de su fragmento, así que si el corpus cambia y los vectores no se regeneran, `comprobar` falla.
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from conocimiento.bm25 import CORPUS
from conocimiento.embeddings import (
    DIMENSIONES,
    MODELO_TITAN,
    Titan,
    codificar,
    decodificar,
    huella,
    texto_fragmento,
)

VECTORES = Path(__file__).resolve().parent / "vectores.json"


def fragmentos(corpus: Path = CORPUS) -> list[dict]:
    return json.loads(corpus.read_text(encoding="utf-8"))["fragmentos"]


def generar(proveedor, corpus: Path = CORPUS, region: str | None = None) -> dict:
    salida = {"modelo": getattr(proveedor, "nombre", "?"), "dimensiones": DIMENSIONES, "normalizado": True,
              "region": region, "generado": dt.date.today().isoformat(), "vectores": {}}
    for f in fragmentos(corpus):
        texto = texto_fragmento(f)
        salida["vectores"][f["id"]] = {"huella": huella(texto), "v": codificar(proveedor.vector_sincrono(texto))}
    salida["tokens"] = getattr(proveedor, "tokens", 0)
    return salida


def desactualizados(datos: dict, corpus: Path = CORPUS) -> list[str]:
    """Los fragmentos sin vector o con un vector de otro texto, y los vectores de fragmentos que ya no existen."""
    vectores = datos.get("vectores", {})
    frags = {f["id"]: huella(texto_fragmento(f)) for f in fragmentos(corpus)}
    malos = [i for i, h in frags.items() if vectores.get(i, {}).get("huella") != h]
    return sorted(malos + [i for i in vectores if i not in frags])


def cargar(ruta: Path = VECTORES) -> tuple[dict, dict[str, list[float]]]:
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    return datos, {i: decodificar(x["v"]) for i, x in datos["vectores"].items()}


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("accion", choices=["generar", "comprobar"])
    a.add_argument("--region", default="us-east-2")
    args = a.parse_args(argv)
    if args.accion == "generar":
        datos = generar(Titan(args.region, espera_s=10.0), region=args.region)
        VECTORES.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{len(datos['vectores'])} vectores de {MODELO_TITAN} en {VECTORES.name} ({datos['tokens']} tokens)")
        return 0
    if not VECTORES.exists():
        print("No hay vectores.json: generarlo con `python -m conocimiento.vectores generar`")
        return 1
    malos = desactualizados(json.loads(VECTORES.read_text(encoding="utf-8")))
    if malos:
        print(f"{len(malos)} vectores no corresponden al corpus: {', '.join(malos[:5])}… Regenerar con `generar`.")
        return 1
    print("Los vectores corresponden al corpus")
    return 0


if __name__ == "__main__":
    sys.exit(main())
