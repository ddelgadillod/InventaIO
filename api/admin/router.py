"""
InventAI/o — Panel de usuarios del gerente (INV-39, H4a): /api/admin, solo para el rol gerente (los demás, 403).

- Crear un usuario con una clave aleatoria que se muestra una sola vez (como seed_usuarios --nube).
- Editar nombre, correo, rol y sucursal. La sucursal sigue al rol (admin/reglas.py).
- Desactivar y activar. Desactivado, el usuario no entra ni renueva su sesión, y sus peticiones dan 403 «Cuenta
  desactivada» desde la siguiente: get_current_user y /refresh revisan `activo` en cada llamada.
- Restablecer la clave, que se muestra una sola vez. Las sesiones abiertas siguen hasta que venzan; para cortarlas
  ya, se desactiva la cuenta.
- No se borran usuarios. Cada acción queda en app.auditoria_usuarios, sin claves.

Sin caché de lecturas (INV-41): estas rutas cambian datos de cuentas y responden siempre lo vigente.
"""
import secrets
from datetime import UTC

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session, aliased

from admin.reglas import (
    Cuenta,
    ReglaRota,
    puede_cambiar_rol,
    puede_desactivar,
    ubicacion_para,
)
from auth.dependencies import require_role
from core.database import get_db
from core.security import hash_password
from core.ubicaciones import cargar_ubicaciones
from models.auditoria import AuditoriaUsuario
from models.usuario import Usuario
from schemas.admin import (
    AuditoriaList,
    EventoAuditoria,
    UsuarioAdmin,
    UsuarioAdminList,
    UsuarioConClave,
    UsuarioCrear,
    UsuarioEditar,
)

router = APIRouter(prefix="/api/admin", tags=["Administración"])
solo_gerente = require_role(["gerente"])

BYTES_CLAVE = 18   # token_urlsafe: 24 caracteres, como seed_usuarios --nube


def _regla(funcion, *args):
    try:
        return funcion(*args)
    except ReglaRota as e:
        raise HTTPException(status_code=e.codigo, detail=e.detalle) from None


def _vista(u: Usuario, ubicaciones: dict[int, dict]) -> UsuarioAdmin:
    return UsuarioAdmin(
        id=u.id, email=u.email, nombre=u.nombre, rol=u.rol, id_sucursal=u.id_sucursal,
        sucursal_nombre=ubicaciones.get(u.id_sucursal, {}).get("nombre") if u.id_sucursal else None,
        activo=u.activo, created_at=u.created_at, updated_at=u.updated_at,
    )


def _buscar(db: Session, id_usuario: int) -> Usuario:
    usuario = db.query(Usuario).filter(Usuario.id == id_usuario).first()
    if usuario is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado")
    return usuario


def _gerentes_activos(db: Session) -> int:
    return db.query(func.count(Usuario.id)).filter(Usuario.rol == "gerente", Usuario.activo.is_(True)).scalar()


def _correo_libre(db: Session, email: str, salvo: int | None = None) -> None:
    consulta = db.query(Usuario.id).filter(func.lower(Usuario.email) == email.lower())
    if salvo is not None:
        consulta = consulta.filter(Usuario.id != salvo)
    if consulta.first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ya existe un usuario con ese correo")


def _auditar(db: Session, actor: Usuario, usuario: Usuario, accion: str, detalle: dict | None = None) -> None:
    db.add(AuditoriaUsuario(id_actor=actor.id, id_usuario=usuario.id, accion=accion, detalle=detalle or {}))


def _cuenta(u: Usuario) -> Cuenta:
    return Cuenta(id=u.id, rol=u.rol, activo=u.activo)


# ── Usuarios ─────────────────────────────────────────
@router.get("/usuarios", response_model=UsuarioAdminList, summary="Usuarios (solo gerente)",
            description="Todos los usuarios, los activos primero, con su sucursal. INV-39 (H4a).")
def listar_usuarios(_: Usuario = Depends(solo_gerente), db: Session = Depends(get_db)):
    ubicaciones = cargar_ubicaciones(db)
    usuarios = db.query(Usuario).order_by(Usuario.activo.desc(), Usuario.nombre).all()
    return UsuarioAdminList(items=[_vista(u, ubicaciones) for u in usuarios])


@router.post("/usuarios", response_model=UsuarioConClave, status_code=status.HTTP_201_CREATED,
             summary="Crear un usuario (solo gerente)",
             description=("Crea la cuenta con una clave aleatoria que se devuelve esta sola vez. La sucursal sigue al "
                          "rol: el gerente va sin sucursal y el administrador de bodega, con la Bodega Central. "
                          "Un correo repetido da 409."))
def crear_usuario(body: UsuarioCrear, actor: Usuario = Depends(solo_gerente), db: Session = Depends(get_db)):
    ubicaciones = cargar_ubicaciones(db)
    id_sucursal = _regla(ubicacion_para, body.rol, body.id_sucursal, ubicaciones)
    _correo_libre(db, body.email)
    clave = secrets.token_urlsafe(BYTES_CLAVE)
    usuario = Usuario(email=body.email.lower(), nombre=body.nombre, rol=body.rol, id_sucursal=id_sucursal,
                      activo=True, password_hash=hash_password(clave))
    db.add(usuario)
    db.flush()
    _auditar(db, actor, usuario, "crear", {"email": usuario.email, "rol": usuario.rol, "id_sucursal": id_sucursal})
    db.commit()
    db.refresh(usuario)
    return UsuarioConClave(usuario=_vista(usuario, ubicaciones), clave=clave)


@router.patch("/usuarios/{id_usuario}", response_model=UsuarioAdmin, summary="Editar un usuario (solo gerente)",
              description=("Cambia nombre, correo, rol o sucursal; solo los campos que vienen. Al cambiar el rol, la "
                           "sucursal se ajusta a él. El gerente no se cambia su propio rol ni deja el sistema sin "
                           "un gerente activo (409)."))
def editar_usuario(id_usuario: int, body: UsuarioEditar, actor: Usuario = Depends(solo_gerente),
                   db: Session = Depends(get_db)):
    usuario = _buscar(db, id_usuario)
    pedidos = body.model_dump(exclude_unset=True)
    if not pedidos:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="No hay nada que cambiar")
    ubicaciones = cargar_ubicaciones(db)
    rol = pedidos.get("rol") or usuario.rol
    _regla(puede_cambiar_rol, actor.id, _cuenta(usuario), rol, _gerentes_activos(db))
    nuevos = {"rol": rol}
    if "id_sucursal" in pedidos or rol != usuario.rol:
        base = pedidos["id_sucursal"] if "id_sucursal" in pedidos else (usuario.id_sucursal if rol == usuario.rol else None)
        nuevos["id_sucursal"] = _regla(ubicacion_para, rol, base, ubicaciones)
    if pedidos.get("nombre"):
        nuevos["nombre"] = pedidos["nombre"]
    if pedidos.get("email"):
        _correo_libre(db, pedidos["email"], salvo=usuario.id)
        nuevos["email"] = pedidos["email"].lower()
    cambios = {campo: [getattr(usuario, campo), valor] for campo, valor in nuevos.items() if getattr(usuario, campo) != valor}
    if cambios:
        for campo, (_, valor) in cambios.items():
            setattr(usuario, campo, valor)
        usuario.updated_at = func.now()
        _auditar(db, actor, usuario, "editar", cambios)
        db.commit()
        db.refresh(usuario)
    return _vista(usuario, ubicaciones)


@router.post("/usuarios/{id_usuario}/desactivar", response_model=UsuarioAdmin,
             summary="Desactivar un usuario (solo gerente)",
             description=("Desde la petición siguiente, el usuario recibe 403 «Cuenta desactivada» y no renueva su "
                          "sesión. No se puede desactivar la propia cuenta ni al único gerente activo (409)."))
def desactivar_usuario(id_usuario: int, actor: Usuario = Depends(solo_gerente), db: Session = Depends(get_db)):
    usuario = _buscar(db, id_usuario)
    _regla(puede_desactivar, actor.id, _cuenta(usuario), _gerentes_activos(db))
    if usuario.activo:
        usuario.activo = False
        usuario.updated_at = func.now()
        _auditar(db, actor, usuario, "desactivar")
        db.commit()
        db.refresh(usuario)
    return _vista(usuario, cargar_ubicaciones(db))


@router.post("/usuarios/{id_usuario}/activar", response_model=UsuarioAdmin, summary="Activar un usuario (solo gerente)")
def activar_usuario(id_usuario: int, actor: Usuario = Depends(solo_gerente), db: Session = Depends(get_db)):
    usuario = _buscar(db, id_usuario)
    if not usuario.activo:
        usuario.activo = True
        usuario.updated_at = func.now()
        _auditar(db, actor, usuario, "activar")
        db.commit()
        db.refresh(usuario)
    return _vista(usuario, cargar_ubicaciones(db))


@router.post("/usuarios/{id_usuario}/restablecer-clave", response_model=UsuarioConClave,
             summary="Restablecer la clave de un usuario (solo gerente)",
             description=("Genera una clave aleatoria que se devuelve esta sola vez. Las sesiones abiertas siguen "
                          "hasta que venzan; para cortarlas ya, se desactiva la cuenta."))
def restablecer_clave(id_usuario: int, actor: Usuario = Depends(solo_gerente), db: Session = Depends(get_db)):
    usuario = _buscar(db, id_usuario)
    clave = secrets.token_urlsafe(BYTES_CLAVE)
    usuario.password_hash = hash_password(clave)
    usuario.updated_at = func.now()
    _auditar(db, actor, usuario, "restablecer_clave")
    db.commit()
    db.refresh(usuario)
    return UsuarioConClave(usuario=_vista(usuario, cargar_ubicaciones(db)), clave=clave)


# ── Auditoría ────────────────────────────────────────
@router.get("/auditoria", response_model=AuditoriaList, summary="Actividad del panel de usuarios (solo gerente)",
            description="Las acciones más recientes del panel, sin claves.")
def auditoria(limite: int = Query(50, ge=1, le=200), _: Usuario = Depends(solo_gerente), db: Session = Depends(get_db)):
    actor, usuario = aliased(Usuario), aliased(Usuario)
    filas = (db.query(AuditoriaUsuario, actor.nombre, usuario.nombre)
             .join(actor, actor.id == AuditoriaUsuario.id_actor)
             .join(usuario, usuario.id == AuditoriaUsuario.id_usuario)
             .order_by(AuditoriaUsuario.ocurrido_en.desc(), AuditoriaUsuario.id.desc())
             .limit(limite).all())
    return AuditoriaList(items=[
        # La base guarda NOW() sin zona, en UTC: con la zona, la web la muestra en la hora de Bogotá
        EventoAuditoria(id=a.id, ocurrido_en=a.ocurrido_en.replace(tzinfo=UTC), actor=nombre_actor, usuario=nombre_usuario,
                        accion=a.accion, detalle=a.detalle or {})
        for a, nombre_actor, nombre_usuario in filas
    ])
