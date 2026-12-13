"""
InventAI/o — Resumen diario de alertas por push (INV-71, docs/INV-71-requerimientos.md).

A cada usuario activo con algún dispositivo suscrito le envía «Tienes N alertas críticas en …», con el alcance de su
rol (el mismo cálculo de GET /api/alertas/resumen), y solo si tiene alertas críticas. Lo dispara el temporizador de la
máquina de producción de lunes a sábado a las 13:15, dentro del pod del Core API:

    python -m push.resumen [--forzar]

Los domingos no envía (producción no enciende), salvo con --forzar. Sale con 0 si terminó, y con 2 si no hay clave
VAPID configurada.
"""
import argparse
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from core.ubicaciones import cargar_ubicaciones
from models.usuario import Usuario
from push.servicio import datos_resumen, get_emisor, log, notificar

BOGOTA = ZoneInfo("America/Bogota")


def ubicacion_de(usuario: Usuario, ubicaciones: dict[int, dict]) -> str:
    if usuario.rol == "gerente":
        return "todas las ubicaciones"
    if usuario.rol == "admin_bodega":
        return "la Bodega Central"
    return ubicaciones.get(usuario.id_sucursal, {}).get("nombre", "tu sucursal")


def contar_criticas(db, usuario: Usuario) -> int:
    from alertas.router import _generar_alertas, _get_fecha_inventario

    return len(_generar_alertas(db, usuario, _get_fecha_inventario(db), urgencia_filtro=["critica"]))


def resumir(db, repositorio, emisor, contar=contar_criticas, ahora: datetime | None = None,
            forzar: bool = False) -> dict:
    ahora = ahora or datetime.now(BOGOTA)
    if ahora.weekday() == 6 and not forzar:
        log.info("push resumen: domingo, no se envía")
        return {"omitido": "domingo"}
    ids = repositorio.usuarios_suscritos()
    usuarios = db.query(Usuario).filter(Usuario.id.in_(ids), Usuario.activo.is_(True)).all() if ids else []
    ubicaciones = cargar_ubicaciones(db) if usuarios else {}
    totales = {"usuarios": len(usuarios), "con_criticas": 0, "enviadas": 0, "vencidas": 0, "fallidas": 0}
    for usuario in usuarios:
        criticas = contar(db, usuario)
        if criticas == 0:
            continue
        totales["con_criticas"] += 1
        conteo = notificar(repositorio, emisor, [usuario.id], datos_resumen(criticas, ubicacion_de(usuario, ubicaciones)),
                           "resumen")
        for clave, valor in conteo.items():
            totales[clave] += valor
    log.info("push resumen: %d usuarios suscritos, %d con alertas críticas, %d enviadas", totales["usuarios"],
             totales["con_criticas"], totales["enviadas"])
    return totales


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Resumen diario de alertas por push (INV-71)")
    p.add_argument("--forzar", action="store_true", help="envía también en domingo (para probar)")
    args = p.parse_args(argv)
    emisor = get_emisor()
    if emisor is None:
        print("No hay clave VAPID configurada: no se envía nada", file=sys.stderr)
        return 2
    from core.database import SessionLocal
    from push.repositorio import SuscripcionesPostgres

    with SessionLocal() as db:
        resumir(db, SuscripcionesPostgres(SessionLocal), emisor, forzar=args.forzar)
    return 0


if __name__ == "__main__":
    sys.exit(main())
