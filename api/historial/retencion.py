"""
InventAI/o — Borrado por plazo del historial de Vera (INV-37, docs/INV-37-requerimientos.md).

Una tarea del Core API: al arrancar y cada HISTORIAL_BORRADO_HORAS borra los mensajes de más de
HISTORIAL_RETENCION_DIAS días y las conversaciones que quedan vacías. Así funciona igual en local, en staging y en
producción (que se encienden cada día hábil) sin temporizadores aparte. Un fallo se registra y se reintenta en la vuelta
siguiente; nunca tumba el servicio. Deja una línea con cuántos borró, sin texto.
"""
import asyncio
import logging

from fastapi.concurrency import run_in_threadpool

log = logging.getLogger("inventaio.historial")
if not log.handlers:
    _manejador = logging.StreamHandler()
    _manejador.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_manejador)
    log.setLevel(logging.INFO)


async def borrar_una_vez(historial) -> tuple[int, int] | None:
    try:
        mensajes, conversaciones = await run_in_threadpool(historial.borrar_vencidos)
    except Exception as e:  # noqa: BLE001 -- se reintenta en la vuelta siguiente
        log.warning("historial: el borrado por plazo falló (%s)", type(e).__name__)
        return None
    log.info("historial: borrado por plazo, %d mensajes y %d conversaciones", mensajes, conversaciones)
    return mensajes, conversaciones


async def borrar_periodicamente(historial, horas: float) -> None:
    while True:
        await borrar_una_vez(historial)
        await asyncio.sleep(horas * 3600)
