"""
InventAI/o — Reglas del panel de usuarios del gerente (INV-39, H4a), sin base de datos para probarlas solas.

- La ubicación sigue al rol: el gerente va sin sucursal (ve todas), el administrador de bodega con la Bodega
  Central y el administrador de sucursal con una sucursal que no sea la Bodega.
- El gerente no se desactiva ni se cambia el rol a sí mismo, y nadie deja el sistema sin un gerente activo.
- No se borran usuarios: se desactivan, para conservar la auditoría.
"""
from dataclasses import dataclass

ROLES = ("gerente", "admin_sucursal", "admin_bodega")
BODEGA = "bodega_central"


class ReglaRota(Exception):
    def __init__(self, codigo: int, detalle: str):
        super().__init__(detalle)
        self.codigo = codigo
        self.detalle = detalle


@dataclass(frozen=True)
class Cuenta:
    id: int
    rol: str
    activo: bool


def ubicacion_para(rol: str, id_sucursal: int | None, ubicaciones: dict[int, dict]) -> int | None:
    """La sucursal que le corresponde a un rol. `ubicaciones`: id -> {nombre, tipo}, sin «sin terminal»."""
    if rol == "gerente":
        if id_sucursal is not None:
            raise ReglaRota(422, "El gerente ve todas las ubicaciones: va sin sucursal")
        return None
    if rol == "admin_bodega":
        bodegas = sorted(i for i, u in ubicaciones.items() if u["tipo"] == BODEGA)
        if not bodegas:
            raise ReglaRota(409, "La bodega de datos no tiene Bodega Central")
        if id_sucursal not in (None, bodegas[0]):
            raise ReglaRota(422, "El administrador de bodega va con la Bodega Central")
        return bodegas[0]
    if rol == "admin_sucursal":
        if id_sucursal is None:
            raise ReglaRota(422, "El administrador de sucursal necesita su sucursal")
        ubicacion = ubicaciones.get(id_sucursal)
        if ubicacion is None or ubicacion["tipo"] == BODEGA:
            raise ReglaRota(422, "La sucursal no existe o es la Bodega Central")
        return id_sucursal
    raise ReglaRota(422, f"Rol desconocido: {rol}")


def _ultimo_gerente(cuenta: Cuenta, gerentes_activos: int) -> bool:
    return cuenta.rol == "gerente" and cuenta.activo and gerentes_activos <= 1


def puede_desactivar(id_actor: int, cuenta: Cuenta, gerentes_activos: int) -> None:
    if cuenta.id == id_actor:
        raise ReglaRota(409, "No puede desactivar su propia cuenta")
    if _ultimo_gerente(cuenta, gerentes_activos):
        raise ReglaRota(409, "Es el único gerente activo: el sistema no puede quedar sin gerente")


def puede_cambiar_rol(id_actor: int, cuenta: Cuenta, rol_nuevo: str, gerentes_activos: int) -> None:
    if rol_nuevo == cuenta.rol:
        return
    if cuenta.id == id_actor:
        raise ReglaRota(409, "No puede cambiar su propio rol")
    if _ultimo_gerente(cuenta, gerentes_activos):
        raise ReglaRota(409, "Es el único gerente activo: el sistema no puede quedar sin gerente")
