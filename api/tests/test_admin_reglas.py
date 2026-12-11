"""INV-39 (H4a) — Reglas del panel de usuarios del gerente, sin base de datos (admin/reglas.py)."""
import pytest

from admin.reglas import (
    Cuenta,
    ReglaRota,
    puede_cambiar_rol,
    puede_desactivar,
    ubicacion_para,
)

UBICACIONES = {1: {"nombre": "PRINCIPAL", "tipo": "principal"}, 2: {"nombre": "LA 21", "tipo": "estandar"},
               5: {"nombre": "BODEGA_CENTRAL", "tipo": "bodega_central"}}
GERENTE, OTRO_GERENTE = Cuenta(1, "gerente", True), Cuenta(9, "gerente", True)
ADMIN = Cuenta(3, "admin_sucursal", True)


def codigo(funcion, *args):
    with pytest.raises(ReglaRota) as e:
        funcion(*args)
    return e.value.codigo


def test_la_ubicacion_sigue_al_rol():
    assert ubicacion_para("gerente", None, UBICACIONES) is None
    assert ubicacion_para("admin_bodega", None, UBICACIONES) == 5        # la Bodega Central sola
    assert ubicacion_para("admin_bodega", 5, UBICACIONES) == 5
    assert ubicacion_para("admin_sucursal", 2, UBICACIONES) == 2
    assert ubicacion_para("admin_sucursal", 1, UBICACIONES) == 1


@pytest.mark.parametrize("rol, id_sucursal, esperado", [
    ("gerente", 2, 422),            # el gerente va sin sucursal
    ("admin_bodega", 2, 422),       # la bodega va con la Bodega Central
    ("admin_sucursal", None, 422),  # le falta la sucursal
    ("admin_sucursal", 5, 422),     # la Bodega no es una sucursal
    ("admin_sucursal", 99, 422),    # no existe
    ("cajero", None, 422),
])
def test_ubicaciones_que_no_corresponden(rol, id_sucursal, esperado):
    assert codigo(ubicacion_para, rol, id_sucursal, UBICACIONES) == esperado


def test_sin_bodega_central_no_hay_administrador_de_bodega():
    assert codigo(ubicacion_para, "admin_bodega", None, {2: UBICACIONES[2]}) == 409


def test_nadie_se_desactiva_a_si_mismo_ni_deja_el_sistema_sin_gerente():
    assert codigo(puede_desactivar, 1, GERENTE, 2) == 409                 # a sí mismo
    assert codigo(puede_desactivar, 7, OTRO_GERENTE, 1) == 409            # el único gerente activo
    puede_desactivar(1, OTRO_GERENTE, 2)                                  # otro gerente, con dos activos
    puede_desactivar(1, ADMIN, 1)                                         # un administrador
    puede_desactivar(1, Cuenta(9, "gerente", False), 1)                   # uno ya inactivo no cuenta


def test_el_rol_no_se_cambia_a_si_mismo_ni_al_ultimo_gerente():
    puede_cambiar_rol(1, GERENTE, "gerente", 1)                           # sin cambio
    assert codigo(puede_cambiar_rol, 1, GERENTE, "admin_sucursal", 2) == 409
    assert codigo(puede_cambiar_rol, 7, OTRO_GERENTE, "admin_bodega", 1) == 409
    puede_cambiar_rol(1, OTRO_GERENTE, "admin_bodega", 2)
    puede_cambiar_rol(1, ADMIN, "gerente", 1)
