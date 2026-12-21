"""
Corre el examen del spike contra un modelo y guarda cada corrida (INV-30, criterio 8).

    cd nlp_agent
    python -m evaluacion.correr --modelo qwen3:8b                        # GPU, 3 corridas, las 43 preguntas
    python -m evaluacion.correr --modelo qwen3:8b --modo cpu --timeout 300
    python -m evaluacion.correr --modelo qwen3:8b --preguntas v0-01,v0-15 --corridas 1
    LLM_BASE_URL=http://… python -m evaluacion.correr --modelo … --variante colab --entorno colab
    INVENTAIO_CLAVE_PRUEBA=… python -m evaluacion.correr --modelo qwen3:8b --core-api http://localhost:8000
    python -m evaluacion.correr --modelo qwen3:8b --conjunto v1 [--incluir-pendientes]
    python -m evaluacion.correr --modelo qwen3:8b --conjunto v1 --mlflow --historia INV-33   # y lo registra
    INVENTAIO_CLAVE_PRUEBA=… python -m evaluacion.correr --modelo qwen3:8b --conjunto holdout --core-api … --verificar
    AWS_PROFILE=inventaio-spike INVENTAIO_CLAVE_PRUEBA=… python -m evaluacion.correr --proveedor bedrock \
        --conjunto v1 --core-api http://localhost:8000 --verificar --entorno nube-us-east-2-v1    # INV-67
    AWS_PROFILE=inventaio-spike INVENTAIO_CLAVES_PRUEBA=~/.config/inventaio/claves-staging.json \
        python -m evaluacion.correr --proveedor bedrock --conjunto v1 --verificar \
        --core-api https://inventaio-staging.duckdns.org --entorno staging-v1                    # INV-40

Con `--proveedor bedrock` (INV-67, B12), el modelo corre en Amazon Bedrock con las
credenciales de la cadena estándar de AWS: no se consulta Ollama, el modo es `nube`
y cada pregunta guarda sus tokens de entrada y salida y su costo.

Con `--core-api` (INV-32, T17), las herramientas son las reales del catálogo v1
contra el Core API, con el usuario de prueba del rol de cada pregunta
(api/scripts/seed_usuarios.py; la clave va en INVENTAIO_CLAVE_PRUEBA, o una por usuario en el
archivo de INVENTAIO_CLAVES_PRUEBA, como en staging), y el
prompt es el del agente. Sin él, las del spike con resultados sintéticos.

`--conjunto v1` (INV-31) usa el catálogo y el prompt del agente también con
resultados sintéticos, y califica los hechos con los datos reales cuando va
contra el Core API. Sus preguntas `pendiente` (herramientas que todavía no
existen) se saltan, salvo con `--incluir-pendientes`.

Escribe `resultados/<fecha>_<entorno>/<modelo>_<modo>.jsonl`: una primera línea
`meta` (versión de Ollama, digest del modelo, catálogo, conjunto, equipo) y una
línea por corrida. Sin Docker: solo httpx, pydantic y pydantic-settings.
"""
import argparse
import asyncio
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

from agente.bucle import EjecutorCoreAPI
from agente.mejoras import Mejoras
from agente.prompt import plantilla, prompt_sistema, quien, version_prompt
from core.config import MODELOS_BEDROCK, Settings
from evaluacion import procedencia, version_agente
from evaluacion.arnes import PROMPT_SPIKE, correr_pregunta
from evaluacion.conjunto import cargar, herramientas
from herramientas.catalogo import esquemas
from herramientas.contexto import Contexto
from herramientas.core_api import ClienteCoreAPI
from llm.bedrock import ClienteBedrock, costo_usd
from llm.cliente import ClienteOllama

RESULTADOS = Path(__file__).resolve().parent / "resultados"
# INV-72: el modo real trae respuestas con datos del negocio; por defecto va a la carpeta privada, fuera del repositorio
RESULTADOS_PRIVADOS = Path(__file__).resolve().parents[2] / "evidencias" / "resultados-agente"
# INV-40: los casos de la historia, la guía de uso y la abstención, cada uno con su parte de desarrollo
CONJUNTOS_INV40 = ("inv40", "inv40-b", "inv79", "inv82", "inv82-b", "guia", "guia-dev", "guia-holdout", "guia-rag-dev",
                   "guia-rag-dev-2", "guia-rag-dev-3", "guia-holdout-2", "trampas", "trampas-fechas",
                   "abstencion", "abstencion-dev")
# Los usuarios de prueba de api/scripts/seed_usuarios.py, por rol y sucursal
USUARIOS_PRUEBA = {
    ("gerente", None): "gerente@inventaio.co",
    ("admin_bodega", None): "bodega@inventaio.co",
    ("admin_sucursal", "PRINCIPAL"): "admin.principal@inventaio.co",
    ("admin_sucursal", "LA 21"): "admin.norte@inventaio.co",
    ("admin_sucursal", "GLORIETA"): "admin.sur@inventaio.co",
}


def claves_prueba() -> str | dict[str, str]:
    """INV-40: la clave de los usuarios de prueba. En local es una sola (`INVENTAIO_CLAVE_PRUEBA`, la de
    seed_usuarios); en staging cada usuario tiene la suya (`seed_usuarios --nube`), así que
    `INVENTAIO_CLAVES_PRUEBA` apunta a un JSON {email: clave} fuera del repositorio, con permisos 600."""
    ruta = os.environ.get("INVENTAIO_CLAVES_PRUEBA")
    if ruta:
        archivo = Path(ruta).expanduser()
        if not archivo.is_file():
            sys.exit(f"INVENTAIO_CLAVES_PRUEBA apunta a {archivo}, que no existe")
        if archivo.stat().st_mode & 0o077:
            sys.exit(f"{archivo} tiene claves: déjalo solo para tu usuario (chmod 600)")
        claves = json.loads(archivo.read_text(encoding="utf-8"))
        faltan = sorted(set(USUARIOS_PRUEBA.values()) - set(claves))
        if faltan:
            sys.exit(f"{archivo}: faltan las claves de {', '.join(faltan)}")
        return claves
    clave = os.environ.get("INVENTAIO_CLAVE_PRUEBA")
    if not clave:
        sys.exit("Define INVENTAIO_CLAVE_PRUEBA con la clave de los usuarios de prueba (api/scripts/seed_usuarios.py), "
                 "o INVENTAIO_CLAVES_PRUEBA con el archivo de claves por usuario (staging)")
    return clave


class UsuariosPrueba:
    """Inicia sesión en el Core API con el usuario del rol de cada pregunta. Cada pregunta
    pide un token nuevo: una corrida completa dura más que un token. `clave`: una para todos o una por email."""

    def __init__(self, core_api: str, clave: str | dict[str, str], transport=None):
        self._http = httpx.Client(base_url=core_api, timeout=30, transport=transport)
        self._clave = clave

    def autorizacion(self, rol: str, sucursal: str | None) -> str:
        email = USUARIOS_PRUEBA[(rol, sucursal if rol == "admin_sucursal" else None)]
        clave = self._clave[email] if isinstance(self._clave, dict) else self._clave
        r = self._http.post("/api/auth/login", json={"email": email, "password": clave})
        if r.status_code != 200:
            sys.exit(f"No se pudo iniciar sesión con {email}: {r.status_code}")
        return f"Bearer {r.json()['access_token']}"


def _huella(objeto) -> str:
    return hashlib.sha256(json.dumps(objeto, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


def _gpu() -> str | None:
    try:
        salida = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                                capture_output=True, text=True, timeout=10)
        return salida.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _modelo_info(http: httpx.Client, modelo: str) -> dict:
    tags = http.get("/api/tags", timeout=10).json().get("models", [])
    nombre = modelo if ":" in modelo else f"{modelo}:latest"
    m = next((x for x in tags if x.get("name") == nombre), None)
    if m is None:
        sys.exit(f"El modelo {nombre} no está descargado en {http.base_url}")
    return {"digest": m["digest"][:12], "tamano_gb": round(m.get("size", 0) / 1e9, 2), **m.get("details", {})}


def archivo_salida(entorno: str, modelo: str, modo: str, razonamiento: bool, base: Path = RESULTADOS,
                   real: bool = False) -> Path:
    nombre = (modelo.replace(":", "_").replace("/", "_") + f"_{modo}" + ("_razonamiento" if razonamiento else "")
              + ("_real" if real else ""))
    return base / f"{datetime.now().strftime('%Y-%m-%d')}_{entorno}" / f"{nombre}.jsonl"


async def correr(args, transport: httpx.MockTransport | None = None, credenciales=None) -> Path:
    base = args.base_url.rstrip("/")
    http = httpx.Client(base_url=base, transport=transport)
    bedrock = args.proveedor == "bedrock"
    if bedrock and args.modo == "cpu":
        sys.exit("--modo cpu es de Ollama: con Bedrock el modo es «nube»")
    ajustes = Settings(LLM_PROVEEDOR=args.proveedor, OLLAMA_BASE_URL=base, LLM_MODELO=args.modelo,
                       LLM_TIMEOUT_S=args.timeout, LLM_RAZONAMIENTO=args.razonamiento, LLM_NUM_CTX=args.num_ctx,
                       BEDROCK_REGION=args.region, BEDROCK_ENDPOINT=args.endpoint)
    modo = "nube" if bedrock else args.modo
    conjunto = cargar(args.variante, args.conjunto)
    real = bool(args.core_api)
    if (args.conjunto.startswith("holdout") or args.conjunto in CONJUNTOS_INV40) and not real:
        sys.exit(f"El conjunto {args.conjunto} no tiene resultados sintéticos: se corre contra el Core API (--core-api)")
    if conjunto.hechos_externos and not conjunto.hechos_cargados:
        sys.exit(f"Los hechos de {args.conjunto} están fuera del repositorio: define INVENTAIO_HECHOS_DIR con la carpeta "
                 f"de hechos_{args.conjunto}.json")
    mejoras = Mejoras.desde_texto(args.mejoras)
    catalogo = esquemas(mejoras) if real else herramientas(args.variante, args.conjunto)
    con_agente = real or args.conjunto != "v0"          # prompt del agente; el v0 sintético, el del spike
    if real:
        if args.variante != "local":
            sys.exit("--core-api usa los datos reales: solo con la variante local")
        usuarios = UsuariosPrueba(args.core_api, claves_prueba(), transport=transport)
        core = ClienteCoreAPI(Settings(CORE_API_URL=args.core_api), transport=transport)
    preguntas = [p for p in conjunto.preguntas if args.incluir_pendientes or not p.pendiente]
    if args.preguntas:
        ids = set(args.preguntas.split(","))
        preguntas = [p for p in preguntas if p.id in ids]
    opciones = {"num_gpu": 0} if args.modo == "cpu" else None
    salida = archivo_salida(args.entorno, args.modelo, modo, args.razonamiento,
                            Path(args.salida) if args.salida else RESULTADOS_PRIVADOS if real else RESULTADOS, real=real)
    if salida.exists():
        # El nombre no lleva el conjunto: el 11-nov el holdout-3 pisó el v1 con el mismo --entorno (INV-67)
        sys.exit(f"Ya existe {salida}: usa otro --entorno (p. ej. con el conjunto) para no sobrescribir una corrida")
    cliente = (ClienteBedrock(ajustes, transport=transport, credenciales=credenciales) if bedrock
               else ClienteOllama(ajustes, transport=transport))

    # Calentamiento: carga el modelo (en el modo pedido) antes de medir; su tiempo queda en meta. Con Bedrock,
    # es la primera petición: comprueba las credenciales y el acceso al modelo antes de empezar
    inicio = time.monotonic()
    await cliente.chat([{"role": "user", "content": "Responde solo: listo"}], opciones=opciones)
    carga_s = round(time.monotonic() - inicio, 1)
    if bedrock:
        memoria = {}
        proveedor = {"proveedor": "bedrock", "llm": await cliente.version(), "region": args.region,
                     "endpoint": args.endpoint, "precios_usd_millon": {"entrada": ajustes.BEDROCK_PRECIO_ENTRADA,
                                                                       "salida": ajustes.BEDROCK_PRECIO_SALIDA}}
    else:
        ps = http.get("/api/ps", timeout=10).json().get("models", [])
        memoria = next(({"total_gb": round(m["size"] / 1e9, 2), "vram_gb": round(m.get("size_vram", 0) / 1e9, 2)}
                        for m in ps if m.get("name", "").startswith(args.modelo)), {})
        proveedor = {"modelo_info": _modelo_info(http, args.modelo), "ollama": await cliente.version(), "gpu": _gpu()}

    salida.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "meta": True,
        "modelo": args.modelo, "modo": modo, **proveedor,
        "razonamiento": args.razonamiento, "num_ctx": args.num_ctx, "corridas": args.corridas,
        "entorno": args.entorno, "equipo": platform.node(),
        "conjunto": f"{conjunto.version} ({'real' if real else args.variante}, {len(preguntas)} preguntas)",
        "huella_conjunto": _huella(conjunto.model_dump()), "huella_catalogo": _huella(catalogo),
        "huella_prompt": _huella(plantilla(args.prompt, args.perfil) if con_agente else PROMPT_SPIKE),
        **({"version_prompt": version_prompt(args.prompt, args.perfil)} if con_agente else {}),
        **({"verificar": True} if args.verificar else {}),
        **({"mejoras": mejoras.como_texto()} if mejoras != Mejoras() else {}), "carga_s": carga_s, "memoria": memoria,
        **({"core_api": args.core_api} if real else {}),
        # INV-33 (M3, M4): una sonda (--preguntas) no se compara con la línea base; y de qué código sale
        "tipo": "sonda" if args.preguntas else "completa", "git": procedencia.git(),
        # INV-72: el código del agente con el que corrió (agente/ y herramientas/, también si hay cambios sin commit)
        **({"huella_codigo": h} if (h := version_agente.huella_codigo()) else {}),
        **({"huella_conocimiento": h} if (h := version_agente.huella_conocimiento()) else {}),
        "inicio": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    detenida, gastado = None, 0.0
    with salida.open("w", encoding="utf-8") as f:
        f.write(json.dumps(meta, ensure_ascii=False) + "\n")
        for n in range(1, args.corridas + 1):
            if detenida:
                break
            for p in preguntas:
                antes = dict(cliente.uso) if bedrock else None
                if real:
                    ctx = Contexto(core, usuarios.autorizacion(p.rol, p.sucursal_usuario), uuid.uuid4().hex, mejoras=mejoras)
                    c = await correr_pregunta(cliente, p, catalogo, conjunto.fecha_datos, corrida=n, opciones=opciones,
                                              ejecutor=EjecutorCoreAPI(ctx),
                                              prompt=prompt_sistema(quien(p.rol, p.sucursal_usuario), p.rol,
                                                                    p.sucursal_usuario, args.prompt, args.perfil,
                                                                    catalogo=mejoras.catalogo),
                                              verificar=args.verificar, mejoras=mejoras, limite_s=args.timeout)
                else:
                    prompt = (prompt_sistema(quien(p.rol, p.sucursal_usuario), p.rol, p.sucursal_usuario, args.prompt,
                                             args.perfil, catalogo=mejoras.catalogo) if con_agente else None)
                    c = await correr_pregunta(cliente, p, catalogo, conjunto.fecha_datos, corrida=n, opciones=opciones,
                                              prompt=prompt, verificar=args.verificar, mejoras=mejoras, limite_s=args.timeout)
                if bedrock:
                    c.tokens_entrada = cliente.uso["tokens_entrada"] - antes["tokens_entrada"]
                    c.tokens_salida = cliente.uso["tokens_salida"] - antes["tokens_salida"]
                    c.costo_usd = round(costo_usd(ajustes, c.tokens_entrada, c.tokens_salida), 6)
                f.write(json.dumps(c.como_dict(), ensure_ascii=False) + "\n")
                f.flush()
                cal = c.calificacion
                print(f"[{n}/{args.corridas}] {p.id:7} {'OK ' if cal['acierto'] else '-- '}"
                      f"herr={'s' if cal['herramienta'] else 'n'} fid={'s' if cal['fidelidad'] else 'n'} "
                      f"{c.ms_total / 1000:6.1f}s {c.error or ''}"
                      + (f" US${c.costo_usd:.5f}" if c.costo_usd is not None else ""), flush=True)
                # INV-67: el freno de costo, con el calentamiento incluido. El presupuesto de AWS solo avisa
                gastado = costo_usd(ajustes, cliente.uso["tokens_entrada"], cliente.uso["tokens_salida"]) if bedrock else 0
                if bedrock and gastado >= args.tope_usd:
                    detenida = f"tope de US${args.tope_usd:g} alcanzado (US${gastado:.4f})"
                    break
    await cliente.cerrar()
    if real:
        await core.cerrar()
    if detenida:
        sys.exit(f"Corrida detenida: {detenida}. Queda incompleta en {salida} y no se registra en MLflow")
    if bedrock:
        print(f"Costo estimado de la corrida: US${gastado:.4f} ({cliente.uso['peticiones']} peticiones, "
              f"{cliente.uso['tokens_entrada']} tokens de entrada y {cliente.uso['tokens_salida']} de salida)")
    print(f"Resultados: {salida}")
    if args.mlflow:
        from evaluacion import registro_mlflow
        uri = os.environ.get("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")
        [run_id] = registro_mlflow.registrar([salida], registro_mlflow.ClienteMlflow(uri), args.historia)
        from evaluacion import (
            documentar_mlflow,  # prompts, datasets y la versión del agente del run nuevo
        )
        d = documentar_mlflow.Documentador(uri)
        d.prompts(), d.datasets(), d.versiones(), d.evolucion()          # INV-72: y la evolución del agente
        from evaluacion import trazas_mlflow  # una traza por pregunta × corrida (M2)
        print(f"Trazas: {trazas_mlflow.armar(salida, run_id, uri, args.historia)}")
    return salida


def main(argv=None, transport: httpx.MockTransport | None = None, credenciales=None) -> Path:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--proveedor", choices=["ollama", "bedrock"], default=os.environ.get("LLM_PROVEEDOR", "ollama"),
                   help="INV-67: dónde corre el modelo")
    a.add_argument("--modelo", help="obligatorio con Ollama; con Bedrock, el de MODELOS_BEDROCK para el endpoint si no se da")
    a.add_argument("--region", default=os.environ.get("BEDROCK_REGION", "us-east-2"), help="INV-67: región de Bedrock")
    a.add_argument("--endpoint", choices=["runtime", "mantle"], default=os.environ.get("BEDROCK_ENDPOINT", "runtime"),
                   help="INV-67 (B6): superficie de Chat Completions en Bedrock")
    a.add_argument("--tope-usd", type=float, default=2.0,
                   help="INV-67: con Bedrock, detiene la corrida cuando el costo estimado llega a este valor")
    a.add_argument("--modo", choices=["gpu", "cpu"], default="gpu")
    a.add_argument("--corridas", type=int, default=3)
    a.add_argument("--preguntas", help="ids separados por coma; por defecto todas")
    a.add_argument("--conjunto", choices=["v0", "v1", "holdout", "holdout-2", "holdout-3", *CONJUNTOS_INV40], default="v0",
                   help="conjunto de referencia (v1: INV-31; holdouts: INV-33; los de INV-40; los holdouts y los de "
                        "INV-40, solo con --core-api)")
    a.add_argument("--incluir-pendientes", action="store_true", help="v1: también las preguntas de herramientas que faltan")
    a.add_argument("--variante", choices=["local", "colab"], default="local")
    a.add_argument("--entorno", default="local", help="etiqueta de la carpeta de resultados (local, colab-l4…)")
    a.add_argument("--base-url", default=os.environ.get("LLM_BASE_URL", "http://localhost:11434"))
    a.add_argument("--timeout", type=float, default=120.0, help="segundos por llamada al modelo")
    a.add_argument("--num-ctx", type=int, default=8192)
    a.add_argument("--razonamiento", action="store_true", help="W4: solo para medir la latencia con razonamiento")
    a.add_argument("--prompt", choices=["v1", "v2"], default=os.environ.get("PROMPT_VERSION", "v2"),
                   help="INV-33: el prompt del agente (v2, el del chat; o el v1 congelado de INV-32)")
    a.add_argument("--verificar", action="store_true",
                   help="INV-33 (Z1, Z11): el bucle verifica la respuesta final, reintenta y responde con respaldo")
    a.add_argument("--perfil", choices=["completo", "corto"], default=os.environ.get("PERFIL_PROMPT", "completo"),
                   help="INV-33 (Z8): con --prompt v2, el perfil corto para CPU")
    a.add_argument("--mejoras", default=os.environ.get("MEJORAS", "ninguna"),
                   help="INV-33 (§3f, §3g): «todas», «activas», «correcciones», «ninguna» o una lista de interruptores")
    a.add_argument("--salida", help="carpeta base de los resultados")
    a.add_argument("--core-api", help="INV-32: herramientas reales contra este Core API (p. ej. http://localhost:8000)")
    a.add_argument("--mlflow", action="store_true", help="INV-31: registra la corrida en MLflow (MLFLOW_TRACKING_URI, local)")
    a.add_argument("--historia", help="con --mlflow: la HU que produce la corrida (INV-33…)")
    args = a.parse_args(argv)
    if not args.modelo:
        if args.proveedor != "bedrock":
            a.error("--modelo es obligatorio con Ollama")
        args.modelo = MODELOS_BEDROCK[args.endpoint]
    return asyncio.run(correr(args, transport, credenciales))


if __name__ == "__main__":
    main()
