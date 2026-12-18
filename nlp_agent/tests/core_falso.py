"""
Un Core API simulado con `httpx.MockTransport` (INV-32).

Las formas de las respuestas, los mensajes de error y las cifras salen del
sondeo del 18-oct contra el Core API real con los tres roles (hallazgos C1–C19
de docs/INV-32-requerimientos.md): nombres y códigos de producto reales, la
fecha 2025-12-31, el 403 de `admin_sucursal` y el 422 de la Bodega en el
pronóstico. Guarda cada petición para revisar ruta, parámetros y encabezados.

Los permisos se simulan como en api/core/ubicaciones.py: gerente y admin_bodega
ven todo; admin_sucursal, su sucursal (y la Bodega solo en el stock).
"""
import json
import re
from itertools import product

import httpx

FECHA = "2025-12-31"
SUCURSALES = [(1, "PRINCIPAL", "principal"), (2, "LA 21", "estandar"), (3, "GLORIETA", "estandar"),
              (5, "BODEGA_CENTRAL", "bodega_central")]
NOMBRE = {i: n for i, n, _ in SUCURSALES}
ID = {n: i for i, n, _ in SUCURSALES}
# (id, código, nombre, categoría, unidad). PAPA PASTUSA lleva un código de prueba
PRODUCTOS = [
    (91, "P1632", "HUEVOS *UND", "Huevos", "unidad"),
    (548, "P618", "ARROZ CAROLINA *500 GR", "Arroz", "unidad"),
    (640, "P617", "ARROZ CAROLINA *1000 GR", "Arroz", "unidad"),
    (378, "P615", "ARROZ CAROLINA *3000 GR", "Arroz", "unidad"),
    (958, "P614", "ARROZ CAROLINA *5000 GR", "Arroz", "unidad"),
    (3478, "00805", "ARROZ BETARROZ *500GR", "Arroz", "unidad"),
    (2372, "P3833", "ARROZ CON LECHE ROA TRADICIONAL * 150GR", "Lácteos", "unidad"),
    (3640, "P126", "CAFE CON LECHE COLCAFE *22GR *6 UND", "Lácteos", "unidad"),
    (2238, "P9001", "VELON N. 2 VELAS LUZ DE ORO", "Velas y velones", "unidad"),
    (7001, "P9002", "PAPA PASTUSA *KL", "Frutas y verduras", "kg"),
]
CATEGORIAS = ["Arroz", "Frutas y verduras", "Huevos", "Lácteos", "Velas y velones"]
# (id_producto, id_sucursal, stock, mínimo, días de cobertura, semáforo)
INVENTARIO = [
    (91, 3, 420, 800, 1.6, "critico"), (91, 1, 1250, 800, 9.4, "ok"), (91, 5, 0, 100, 0.0, "critico"),
    (548, 3, 2, 10, 0.3, "critico"), (640, 2, 35, 12, 14.0, "ok"), (2238, 3, 0, 1, 0.0, "critico"),
    (7001, 1, 77.145, 40, 3.2, "ok"), (3478, 2, -44, 0, -347.4, "inconsistencia"),
]
# Unidades vendidas en 30 días (INV-65); en la Bodega, las de la red
VENTAS_30D = {(91, 3): 4497.0, (91, 1): 4608.0, (91, 5): 11006.0, (548, 3): 13.0, (7001, 1): 210.5}
ALERTAS = [
    (2238, 3, "stock_critico", "critica", "Stock 0 unidades; mínimo 1 unidad"),
    (548, 3, "stock_critico", "critica", "Stock 2 unidades; mínimo 10 unidades"),
    (3478, 2, "inconsistencia_inventario", "critica", "Stock negativo en la foto (-44 unidades): verificar el conteo"),
    (91, 1, "sin_movimiento", "media", "Sin ventas en 30 días"),
]
ALERTAS_ML = [
    (91, 3, "riesgo_desabastecimiento_ml", "critica", "ambos",
     "Stock 420 unidades; según el pronóstico (3.871 unidades en 15 días hábiles) alcanza 1,6 días hábiles"),
    (640, 2, "sobrestock_previsto_ml", "media", "ml", "Stock 35 unidades; el pronóstico prevé 4 unidades en 15 días hábiles"),
]
INTERPRETACION = ("Demanda estable, producto perecedero. Proyección: 3.871 unidades en 15 días hábiles. El límite "
                  "superior no incluye margen de seguridad: el modelo evita sobre-stock para reducir merma. No usar "
                  "como cota de reposición.")
# Traslados sugeridos (INV-33, B3): filas reales de /api/ml/recomendaciones/transferencias del 21-oct
# (PRINCIPAL recibe 88: 81 de la Bodega, 5 de GLORIETA y 2 de LA 21; y envía 1 a LA 21)
TRASLADOS = [
    # (código, nombre, categoría, origen, destino, cantidad, unidad, urgencia, días hasta agotarse, llega tarde)
    ("00257", "MASMELO MILLOWS * 75GR", "Confitería", "BODEGA_CENTRAL", "PRINCIPAL", 8, "unidad", "urgente", 4.0, False),
    ("00332", "NATILLA MORITO / LA VALLE  *200GR", "Harinas", "BODEGA_CENTRAL", "PRINCIPAL", 23, "unidad", "urgente", 3.4, False),
    ("00380", "DURAZNO MARIA JOSE*  425 / 410 GR 24", "Conservas", "BODEGA_CENTRAL", "PRINCIPAL", 13, "unidad", "urgente", 0.0, True),
    ("P1632", "HUEVOS *UND", "Huevos", "GLORIETA", "PRINCIPAL", 120, "unidad", "alta", 7.5, False),
    ("P618", "ARROZ CAROLINA *500 GR", "Arroz", "PRINCIPAL", "LA 21", 12, "unidad", "normal", 12.0, False),
]
COMPRAS = [
    # (código, nombre, categoría, destino, cantidad, unidad, urgencia, días hasta agotarse, necesidad por sucursal)
    ("00002", "CHOCOLAT JET BURBUJA *12 UND", "Confitería", "BODEGA_CENTRAL", 4, "unidad", "normal", 10.5, {"LA 21": 1.2}),
    ("P618", "ARROZ CAROLINA *500 GR", "Arroz", "BODEGA_CENTRAL", 24, "unidad", "urgente", 0.3, {"GLORIETA": 8.0, "LA 21": 2.5}),
    ("P9002", "PAPA PASTUSA *KL", "Frutas y verduras", "PRINCIPAL", 120, "kg", "alta", 3.2, {"PRINCIPAL": 118.4}),
    ("P1632", "HUEVOS *UND", "Huevos", "GLORIETA", 900, "unidad", "urgente", 1.6, {"GLORIETA": 880.0}),
]
PERFILES = {
    "Bearer token-de-prueba": ("gerente", None),
    "Bearer token-bodega": ("admin_bodega", "BODEGA_CENTRAL"),
    "Bearer token-la21": ("admin_sucursal", "LA 21"),
}
EMAILS = {"gerente@inventaio.co": "Bearer token-de-prueba", "bodega@inventaio.co": "Bearer token-bodega",
          "admin.norte@inventaio.co": "Bearer token-la21", "admin.principal@inventaio.co": "Bearer token-principal",
          "admin.sur@inventaio.co": "Bearer token-glorieta"}
PERFILES |= {"Bearer token-principal": ("admin_sucursal", "PRINCIPAL"), "Bearer token-glorieta": ("admin_sucursal", "GLORIETA")}


def _prediccion_con_fecha(cuerpo: dict, pid: int, codigo: str, sucursal: str, q50: float) -> httpx.Response:
    """INV-79: el contrato de INV-62 para una fecha elegida, con días hábiles corridos (sin cierres) para simplificar.
    Pasada (inicio ≤ FECHA): con lo que se sabía el día anterior y las ventas reales (90 % del pronóstico); futura:
    con los datos a FECHA. Rango: reparto (≤ 15 días hábiles) o ventanas encadenadas, recortadas al rango."""
    from datetime import date, timedelta
    if cuerpo.get("fecha_corte"):
        return httpx.Response(422, json={"detail": "fecha_corte no se combina con fecha_inicio ni con fecha_fin."})
    hoy, ultimo = date(2026, 11, 18), date.fromisoformat(FECHA)
    inicio = date.fromisoformat(cuerpo["fecha_inicio"]) if cuerpo.get("fecha_inicio") else hoy + timedelta(days=1)
    pasado = inicio <= ultimo
    datos = inicio - timedelta(days=1) if pasado else ultimo
    hasta = inicio + timedelta(days=14)
    def real(d, h):
        return round(q50 / 15 * ((h - d).days + 1) * 0.9, 1) if h <= ultimo else None
    respuesta = {"producto_id": codigo, "id_producto": pid, "sucursal_id": sucursal, "id_sucursal": ID[sucursal],
                 "horizonte_dias": 15, "rama": "suave_perecedero", "prediccion_q50": q50,
                 "intervalo_confianza": {"limite_inferior": 0.0, "limite_superior": 3094.03, "alpha_negocio": 0.167},
                 "interpretacion": INTERPRETACION, "fecha_features": datos.isoformat(), "fecha_datos": datos.isoformat(),
                 "fecha_operacion": (datos if pasado else hoy).isoformat(), "ventana_desde": inicio.isoformat(),
                 "ventana_hasta": hasta.isoformat(), "dias_habiles_sin_datos": 0 if pasado else (inicio - ultimo).days - 1,
                 "fuera_de_lo_medido": not pasado and (inicio - ultimo).days > 91, "ventas_reales_ventana": real(inicio, hasta),
                 "rango": None}
    if cuerpo.get("fecha_fin"):
        fin = date.fromisoformat(cuerpo["fecha_fin"])
        if fin < inicio:
            return httpx.Response(422, json={"detail": "fecha_fin es anterior al inicio del rango."})
        dias = (fin - inicio).days + 1
        if dias > 90:
            return httpx.Response(422, json={"detail": "El rango pasa de 90 días hábiles."})
        ventanas, d = [], inicio
        while d <= fin:
            h = min(d + timedelta(days=14), fin)
            n = (h - d).days + 1
            ventanas.append({"desde": d.isoformat(), "hasta": h.isoformat(), "dias_habiles": n,
                             "prediccion_q50_aproximada": round(q50 * n / 15, 1), "ventas_reales": real(d, h)})
            d = h + timedelta(days=1)
        respuesta["rango"] = {"desde": inicio.isoformat(), "hasta": fin.isoformat(), "dias_habiles": dias,
                              "prediccion_q50_aproximada": round(sum(v["prediccion_q50_aproximada"] for v in ventanas), 1),
                              "metodo": "reparto" if dias <= 15 else "ventanas_encadenadas", "ventanas": ventanas,
                              "ventas_reales": real(inicio, fin), "fuera_de_lo_medido": False, "aproximado": True}
    return httpx.Response(200, json=respuesta)


def _catalogo(i: int, c: str, n: str, cat: str, u: str) -> dict:
    """INV-40: el producto del catálogo con un precio y un costo ilustrativos (margen del 25 %)."""
    precio = 1000.0 + i
    return {"id_producto": i, "codigo_item": c, "nombre": n, "familia": cat, "clase": None, "categoria": cat,
            "es_perecedero": False, "unidad_medida": "UND", "unidad": u, "precio_base": precio, "costo_base": precio * 0.75,
            "margen_pct": 25.0, "iva_pct": 19.0}


CORRECCIONES = {"arrox": "arroz", "huebos": "huevos"}


def _lista(q, nombre: str) -> list[str]:
    return [x for v in q.get_list(nombre) for x in v.split(",") if x]


def _medidas(i: int, factor: float = 1.0) -> dict:
    valor = 1000.0 * (i + 1) * factor
    costo = valor * (0.80 + 0.01 * (i % 5))
    return {"cantidad": 10.0 * (i + 1) * factor, "valor_total": valor, "costo_total": costo, "margen": valor - costo,
            "margen_pct": round(100 * (valor - costo) / valor, 2), "transacciones": i + 1}


def _analisis(q, sid: int | None) -> dict:
    """INV-72: GET /api/reportes/ventas/analisis con su forma real; la fila i vende 1.000 × (i + 1) pesos y el año
    anterior, el 80 % de eso (variación del 25 %)."""
    dims = _lista(q, "dimensiones")
    anios = sorted({int(a) for a in _lista(q, "anios")}) or None
    meses = sorted({int(m) for m in _lista(q, "meses")}) or None
    codigos = _lista(q, "productos")
    if faltan := [c for c in codigos if not any(x[1] == c for x in PRODUCTOS)]:
        raise LookupError(f"No existen los productos: {', '.join(faltan)}")
    valores = {"anio": [str(a) for a in (anios or [2022, 2023, 2024, 2025])],
               "trimestre": [f"{a}-T{t}" for a in (anios or [2025]) for t in range(1, 5)],
               "mes": [f"{a}-{m:02d}" for a in (anios or [2025]) for m in (meses or range(1, 13))],
               "sucursal": [NOMBRE[sid]] if sid else ["PRINCIPAL", "LA 21", "GLORIETA"],
               "categoria": [q["categoria"]] if q.get("categoria") else CATEGORIAS[:3],
               "producto": codigos or ["P1632", "P618"]}
    filas = []
    for i, combinacion in enumerate(product(*(valores[d] for d in dims))):
        # Todos los periodos completos: los parciales se prueban aparte (test_inv72_analisis)
        fila = {"dimensiones": dict(zip(dims, combinacion, strict=True)), **_medidas(i), "dias_con_ventas": 366}
        if "producto" in dims:
            x = next(x for x in PRODUCTOS if x[1] == fila["dimensiones"]["producto"])
            fila |= {"producto_nombre": x[2], "unidad": x[4]}
        if q.get("comparar") == "true":
            anterior = _medidas(i, 0.8)
            fila |= {"anterior": anterior, "variacion_valor_pct": 25.0, "variacion_cantidad_pct": 25.0}
        filas.append(fila)
    orden = q.get("orden", "natural")
    clave = {"valor": "valor_total", "cantidad": "cantidad", "margen": "margen", "margen_pct": "margen_pct"}.get(orden)
    ascendente = q.get("ascendente", "true" if clave is None else "false") == "true"
    filas.sort(key=(lambda f: f[clave]) if clave else (lambda f: tuple(f["dimensiones"].values())), reverse=not ascendente)
    total = {k: sum(f[k] for f in filas) for k in ("cantidad", "valor_total", "costo_total", "margen", "transacciones")}
    total["margen_pct"] = round(100 * total["margen"] / total["valor_total"], 2) if total["valor_total"] else None
    unidades = {x[4] for x in PRODUCTOS if x[1] in codigos}
    return {"dimensiones": dims, "filas": filas[:int(q.get("limite", 200))], "filas_totales": len(filas), "total": total,
            "orden": orden, "ascendente": ascendente, "limite": int(q.get("limite", 200)), "comparar": q.get("comparar") == "true",
            "fecha_inicio": q.get("fecha_inicio", "2022-01-02"), "fecha_fin": q.get("fecha_fin", FECHA), "meses": meses,
            "anios": anios, "sucursal": NOMBRE[sid] if sid else None, "categoria": q.get("categoria"),
            "productos": [{"codigo": x[1], "nombre": x[2], "unidad": x[4]} for x in PRODUCTOS if x[1] in codigos] or None,
            "unidades_mixtas": len(unidades) != 1, "datos_desde": "2022-01-02", "datos_hasta": FECHA}


def _producto(pid: int) -> tuple:
    return next(p for p in PRODUCTOS if p[0] == pid)


def _ilike(texto: str, valor: str) -> bool:
    return texto.lower() in valor.lower()


def _pagina(items: list, params, defecto: int | None = 20) -> dict:
    page, size = params.get("page"), params.get("page_size")
    if page is None and size is None and defecto is None:
        return {"items": items, "total": len(items), "page": None, "page_size": None, "pages": None}
    page, size = int(page or 1), int(size or defecto or 50)
    return {"items": items[(page - 1) * size: page * size], "total": len(items), "page": page, "page_size": size,
            "pages": -(-len(items) // size)}


class CoreFalso:
    def __init__(self):
        self.peticiones: list[httpx.Request] = []
        self.forzar: dict[str, tuple[int, object]] = {}     # ruta -> (status, detail)
        self.caido = False
        self.lento = False

    def params(self, i: int = -1) -> dict:
        q = self.peticiones[i].url.params
        return {k: (q.get_list(k) if len(q.get_list(k)) > 1 else q[k]) for k in q.keys()}

    def rutas(self) -> list[str]:
        return [p.url.path for p in self.peticiones]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.peticiones.append(request)
        if self.caido:
            raise httpx.ConnectError("conexión rechazada", request=request)
        if self.lento:
            raise httpx.ReadTimeout("lento", request=request)
        ruta = request.url.path
        if ruta in self.forzar:
            status, detail = self.forzar[ruta]
            return httpx.Response(status, json={"detail": detail})
        if ruta == "/api/auth/login":
            token = EMAILS.get(json.loads(request.content)["email"])
            return httpx.Response(200 if token else 401, json={"access_token": token.split()[1]} if token else {"detail": "Credenciales inválidas"})
        perfil = PERFILES.get(request.headers.get("authorization", ""))
        if perfil is None:
            return httpx.Response(401, json={"detail": "Token inválido o expirado"})
        rol, propia = perfil
        q = request.url.params
        try:
            return self._responder(request, ruta, q, rol, propia)
        except PermissionError as exc:
            return httpx.Response(403, json={"detail": str(exc)})

    def _ubicacion(self, q, rol, propia, stock: bool = False) -> int | None:
        sid = int(q["sucursal_id"]) if "sucursal_id" in q else None
        if rol == "admin_sucursal":
            if sid is None:
                return ID[propia]
            if sid != ID[propia] and not (stock and sid == 5):
                extra = "" if stock else "; la Bodega Central, solo en el stock" if sid == 5 else ""
                raise PermissionError(f"Solo puede consultar su sucursal ({propia}){extra}")
        return sid

    def _responder(self, request, ruta, q, rol, propia) -> httpx.Response:
        if ruta == "/api/auth/me":
            return httpx.Response(200, json={"id": 3, "email": "admin.norte@inventaio.co", "nombre": "Andrés Rivera",
                                             "rol": rol, "id_sucursal": ID.get(propia), "sucursal_nombre": propia,
                                             "activo": True, "created_at": "2026-03-16T02:22:45"})
        if ruta == "/api/consulta/sucursales":
            items = [{"id_sucursal": i, "codigo_tienda": i, "nombre": n, "ciudad": None, "departamento": None, "tipo": t,
                      "cluster": None, "factor_volumen": None} for i, n, t in SUCURSALES]
            return httpx.Response(200, json={"items": items, "total": len(items)})
        if ruta == "/api/consulta/categorias":
            return httpx.Response(200, json={"items": [{"categoria": c, "total_productos": 1} for c in CATEGORIAS],
                                             "total": len(CATEGORIAS)})
        if ruta == "/api/consulta/productos":
            b = q.get("busqueda", "")

            def buscar(texto):
                return sorted((_catalogo(i, c, n, cat, u) for i, c, n, cat, u in PRODUCTOS
                               if (_ilike(texto, n) or _ilike(texto, c)) and q.get("categoria") in (None, cat)),
                              key=lambda x: x["nombre"])
            items, corregida = buscar(b), None
            if not items and b and q.get("tolerante") == "true":
                # INV-72: la corrección del Core API real («arrox» → «arroz»), con un vocabulario fijo
                corregida = " ".join(CORRECCIONES.get(w.lower(), w) for w in b.split())
                items = buscar(corregida) if corregida != b else []
                corregida = corregida if corregida != b else None
            return httpx.Response(200, json={**_pagina(items, q), "busqueda_corregida": corregida})
        if m := re.fullmatch(r"/api/consulta/productos/(\d+)", ruta):
            # INV-40: el detalle con los proveedores; el precio y el costo son ilustrativos
            fila = next((x for x in PRODUCTOS if x[0] == int(m.group(1))), None)
            if fila is None:
                return httpx.Response(404, json={"detail": "Producto no encontrado"})
            return httpx.Response(200, json={**_catalogo(*fila), "proveedores": ["Proveedor de prueba"]})
        if ruta == "/api/consulta/inventario":
            sid = self._ubicacion(q, rol, propia, stock=True)
            filas = []
            for pid, s, stock, minimo, cob, sem in INVENTARIO:
                _, _, nombre, cat, unidad = _producto(pid)
                if (sid and s != sid) or (q.get("semaforo") and q["semaforo"] != sem) or \
                        (q.get("categoria") and q["categoria"] != cat) or not _ilike(q.get("busqueda", ""), nombre):
                    continue
                filas.append({"id_producto": pid, "nombre_producto": nombre, "categoria": cat, "es_perecedero": False,
                              "unidad": unidad, "sucursal": NOMBRE[s], "id_sucursal": s,
                              "tipo_ubicacion": "bodega_central" if s == 5 else "sucursal", "stock_disponible": float(stock),
                              "stock_bodega": None, "stock_minimo": float(minimo), "stock_maximo": float(minimo) * 3,
                              "punto_reorden": float(minimo), "dias_cobertura": cob, "semaforo": sem,
                              "ventas_30d": VENTAS_30D.get((pid, s), 0.0), "fecha": FECHA})
            return httpx.Response(200, json={**_pagina(filas, q), "fecha_inventario": FECHA})
        if ruta in ("/api/alertas", "/api/alertas/ml"):
            sid = self._ubicacion(q, rol, propia)
            ml = ruta.endswith("/ml")
            filas = []
            for fila in ALERTAS_ML if ml else ALERTAS:
                pid, s, tipo, urgencia = fila[:4]
                if (sid and s != sid) or (q.get_list("tipo") and tipo not in q.get_list("tipo")) or \
                        (q.get_list("urgencia") and urgencia not in q.get_list("urgencia")):
                    continue
                _, codigo, nombre, cat, unidad = _producto(pid)
                item = {"id_producto": pid, "nombre_producto": nombre, "categoria": cat, "sucursal": NOMBRE[s],
                        "id_sucursal": s, "tipo_ubicacion": "sucursal", "tipo": tipo, "urgencia": urgencia,
                        "valor": 0.0, "umbral": 0.0, "detalle": fila[-1], "fecha": FECHA}
                if ml:
                    item |= {"codigo_item": codigo, "origen": fila[4], "unidad": unidad, "stock": 0.0, "q50": 0.0,
                             "accion": "compra", "llega_tarde": None, "fecha_pronostico": FECHA}
                filas.append(item)
            cuerpo = {**_pagina(filas, q, defecto=None), "fecha_inventario": FECHA}
            if ml:
                cuerpo |= {"resumen": {"total": 1587, "riesgo_desabastecimiento_ml": 866, "sobrestock_previsto_ml": 721,
                                       "critica": 483, "alta": 383, "media": 721, "ambos": 395, "ml": 1192},
                           "fecha_pronostico": FECHA, "politicas": {}, "calculado_en": "2026-10-19T03:38:01Z"}
            return httpx.Response(200, json=cuerpo)
        if ruta == "/api/alertas/resumen":
            sid = self._ubicacion(q, rol, propia)
            datos = {"BODEGA_CENTRAL": (592, 79, 15), "PRINCIPAL": (297, 138, 873), "GLORIETA": (243, 109, 1092),
                     "LA 21": (202, 60, 752)}
            items = [{"sucursal": n, "id_sucursal": ID[n], "tipo_ubicacion": "sucursal",
                      "contadores": {"critica": c, "alta": a, "media": m, "total": c + a + m}}
                     for n, (c, a, m) in datos.items() if not sid or ID[n] == sid]
            return httpx.Response(200, json={
                "items": items, "global_": {"critica": 1334, "alta": 386, "media": 2732, "total": 4452},
                "por_tipo": {"inconsistencia_inventario": 220, "stock_critico": 1114, "stock_bajo": 386,
                             "sin_movimiento": 2453, "rotacion_baja": 279}, "fecha_inventario": FECHA})
        if ruta == "/api/ml/predict":
            cuerpo = json.loads(request.content)
            sucursal = cuerpo["sucursal_id"]
            if sucursal == "BODEGA_CENTRAL":
                return httpx.Response(422, json={"detail": "La sucursal BODEGA_CENTRAL (bodega_central) no es una sucursal "
                                                           "física: el modelo solo se entrenó con PRINCIPAL, LA 21 y GLORIETA."})
            if rol == "admin_sucursal" and sucursal != propia:
                raise PermissionError(f"Solo puede pronosticar su sucursal ({propia})")
            pid, codigo, *_ = next(p for p in PRODUCTOS if p[1] == cuerpo["producto_id"])
            q50 = {"GLORIETA": 3871.25, "PRINCIPAL": 2050.0, "LA 21": 1290.4}[sucursal]
            if cuerpo.get("fecha_inicio") or cuerpo.get("fecha_fin"):
                return _prediccion_con_fecha(cuerpo, pid, codigo, sucursal, q50)
            return httpx.Response(200, json={
                "producto_id": codigo, "id_producto": pid, "sucursal_id": sucursal, "id_sucursal": ID[sucursal],
                "horizonte_dias": cuerpo.get("horizonte", 15), "rama": "suave_perecedero",
                "prediccion_q50": round(q50 * cuerpo.get("horizonte", 15) / 15, 2),
                "intervalo_confianza": {"limite_inferior": 0.0, "limite_superior": 3094.03, "alpha_negocio": 0.167},
                "interpretacion": INTERPRETACION, "fecha_features": FECHA, "modelo_entrenado_en": "2026-09-25T01:30:56+00:00"})
        if m := re.fullmatch(r"/api/consulta/productos/(\d+)/ventas", ruta):
            pid = int(m.group(1))
            sid = int(q["sucursal_id"]) if "sucursal_id" in q else None
            if rol == "admin_sucursal":
                if sid not in (None, ID[propia]):
                    raise PermissionError(f"Solo puede consultar su sucursal ({propia})")
                sid = ID[propia]
            elif sid is None:
                return httpx.Response(422, json={"detail": "sucursal_id es obligatorio. Válidos: 1 (PRINCIPAL), 2 (LA 21), 3 (GLORIETA)"})
            _, codigo, nombre, cat, unidad = _producto(pid)
            n = int(q.get("ventanas", 8))
            base = [(f"2025-{mes:02d}-02", f"2025-{mes:02d}-16", 3000.0 + 100 * mes) for mes in range(1, 13)]
            ventanas = base[-(n - 2):] if n > 2 else []
            ventanas += [("2025-12-02", "2025-12-16", 3722.0), ("2025-12-17", "2025-12-31", 4497.0)]
            return httpx.Response(200, json={
                "id_producto": pid, "codigo_item": codigo, "nombre_producto": nombre, "categoria": cat, "unidad": unidad,
                "id_sucursal": sid, "sucursal": NOMBRE[sid], "horizonte_dias_habiles": 15, "fecha_fin": FECHA,
                "ventanas": [{"desde": d, "hasta": h, "unidades": u} for d, h, u in ventanas[-n:]]})
        if ruta == "/api/consulta/inventario/resumen":
            sid = self._ubicacion(q, rol, propia, stock=True)
            por_sucursal: dict[int, dict] = {}
            for _, s, *_resto, sem in INVENTARIO:
                if sid and s != sid:
                    continue
                c = por_sucursal.setdefault(s, {"ok": 0, "bajo": 0, "critico": 0, "inconsistencia": 0, "total": 0})
                c[sem] += 1
                c["total"] += 1
            total = {k: sum(c[k] for c in por_sucursal.values()) for k in ("ok", "bajo", "critico", "inconsistencia", "total")}
            return httpx.Response(200, json={
                "items": [{"sucursal": NOMBRE[s], "id_sucursal": s, "tipo_ubicacion": "bodega_central" if s == 5 else "sucursal",
                           "contadores": c, "fecha_inventario": FECHA} for s, c in sorted(por_sucursal.items())],
                "global_": total, "fecha_inventario": FECHA})
        if ruta == "/api/ml/recomendaciones/transferencias":
            sucursal = q.get("sucursal")
            por_rol = False
            if rol == "admin_sucursal":
                if sucursal and sucursal.upper() != propia:
                    raise PermissionError(f"Solo puede consultar su sucursal ({propia})")
                sucursal, por_rol = propia, sucursal is None
            filas = [{"producto_id": c, "nombre_producto": n, "categoria": cat, "origen": o, "destino": d, "cantidad": k,
                      "unidad": u, "urgencia": urg, "dias_hasta_agotarse": dias, "fecha_llegada": "2026-01-03",
                      "dias_habiles_llegada": 2, "llega_tarde": tarde}
                     for c, n, cat, o, d, k, u, urg, dias, tarde in TRASLADOS
                     if (not sucursal or sucursal in (o, d)) and (not q.get("urgencia") or urg == q["urgencia"])
                     and (not q.get("categoria") or cat == q["categoria"])]
            return httpx.Response(200, json={
                "fecha_inventario": FECHA, "fecha_pronostico": FECHA, "horizonte_dias": 15, "politicas": {}, "traslados": filas,
                "alertas": [], "no_encontrados": [], "resumen": {"traslados": len(filas)},
                "filtros_aplicados": {"sucursal": sucursal, "sucursal_por_rol": por_rol, "categoria": q.get("categoria"),
                                      "urgencia": q.get("urgencia")}, "calculado_en": "2026-10-21T19:13:49Z"})
        if ruta == "/api/reportes/ventas":
            # INV-33 (B4): cantidades reales de ARROZ DIANA *500 GR (P626) por año en toda la red y del mes de
            # diciembre de 2025 (red y LA 21), del 21-oct; los valores en pesos son ilustrativos
            sid = self._ubicacion(q, rol, propia)
            producto = None
            if q.get("producto"):
                # INV-40: cualquier producto del catálogo falso; P626 conserva sus cifras por año
                fila = next((x for x in PRODUCTOS if x[1] == q["producto"]), None)
                if fila is None and q["producto"] != "P626":
                    return httpx.Response(404, json={"detail": f"No existe el producto {q['producto']}"})
                producto = ({"codigo": "P626", "nombre": "ARROZ DIANA *500 GR", "unidad": "unidad"} if q["producto"] == "P626"
                            else {"codigo": fila[1], "nombre": fila[2], "unidad": fila[4]})
            por_anio = [("2022", 7750.0, 1.0e6), ("2023", 9076.0, 1.0e6), ("2024", 12427.0, 1.0e6), ("2025", 13181.0, 1.0e6)]
            if q.get("agrupacion") == "anio" and producto:
                filas = [(a, k, v) for a, k, v in por_anio if a >= q.get("fecha_inicio", "2000")[:4]]
            else:
                filas = [(f"{q.get('fecha_fin', FECHA)[:7]}", 21714.0 if sid == 2 else 148896.0, 1.0e6)]
            items = [{"periodo": per, "cantidad": k, "valor_total": v, "costo_total": v * 0.8, "margen": v * 0.2,
                      "transacciones": 10} for per, k, v in filas]
            return httpx.Response(200, json={
                "items": items, "total_cantidad": sum(i["cantidad"] for i in items), "total_valor": sum(i["valor_total"] for i in items),
                "total_margen": sum(i["margen"] for i in items), "agrupacion": q.get("agrupacion", "dia"),
                "fecha_inicio": q.get("fecha_inicio", "2025-12-01"), "fecha_fin": q.get("fecha_fin", FECHA),
                "datos_desde": "2022-01-02", "datos_hasta": FECHA, "producto": producto})
        if ruta == "/api/reportes/ventas/analisis":
            try:
                return httpx.Response(200, json=_analisis(q, self._ubicacion(q, rol, propia)))
            except LookupError as exc:
                return httpx.Response(404, json={"detail": str(exc)})
        if ruta == "/api/reportes/ventas/top-productos":
            # INV-40: el ranking por valor de los primeros productos del catálogo falso, con el filtro del rol
            sid = self._ubicacion(q, rol, propia)
            factor = 0.3 if sid else 1.0
            elegidos = [x for x in PRODUCTOS if not q.get("categoria") or x[3] == q["categoria"]][:int(q.get("limite", 10))]
            items = [{"id_producto": pid, "nombre": nombre, "categoria": cat, "cantidad": 100.0 * (n + 1) * factor,
                      "valor_total": 1.0e6 / (n + 1) * factor, "margen": 2.0e5 / (n + 1) * factor,
                      "participacion_pct": 10.0 / (n + 1)} for n, (pid, _, nombre, cat, _) in enumerate(elegidos)]
            fin = q.get("fecha_fin", FECHA)
            return httpx.Response(200, json={"items": items, "fecha_inicio": q.get("fecha_inicio", f"{fin[:7]}-01"),
                                             "fecha_fin": fin, "total_valor": 1.0e7 * factor})
        if ruta == "/api/ml/recomendaciones/compras":
            sucursal = q.get("sucursal")
            por_rol = False
            if rol == "admin_sucursal":
                if sucursal and sucursal.upper() != propia:
                    raise PermissionError(f"Solo puede consultar su sucursal ({propia})")
                sucursal, por_rol = propia, sucursal is None
            lineas = []
            for codigo, nombre, cat, destino, cantidad, unidad, urgencia, dias, necesidades in COMPRAS:
                if (q.get("urgencia") and urgencia != q["urgencia"]) or (q.get("categoria") and q["categoria"] != cat):
                    continue
                if sucursal and sucursal != "BODEGA_CENTRAL" and sucursal not in necesidades:
                    continue
                lineas.append({"producto_id": codigo, "nombre_producto": nombre, "categoria": cat, "destino": destino,
                               "tipo_destino": "bodega_central" if destino == "BODEGA_CENTRAL" else "sucursal",
                               "grupo": "quincenal", "cantidad": cantidad, "unidad": unidad, "urgencia": urgencia,
                               "dias_hasta_agotarse": dias, "fecha_pedido": "2026-01-02", "fecha_llegada": "2026-01-07",
                               "fecha_llegada_sucursal": "2026-01-09", "llega_tarde": urgencia == "urgente",
                               "necesidad": sum(necesidades.values()),
                               "necesidad_sucursal": necesidades.get(sucursal) if sucursal and sucursal != "BODEGA_CENTRAL" else None,
                               "sobrante_bodega": 0.0, "motivo": "reposicion", "detalle": None})
            kg = sum(x["cantidad"] for x in lineas if x["unidad"] == "kg")
            return httpx.Response(200, json={
                "fecha_inventario": FECHA, "fecha_pronostico": FECHA, "lead_time_dias": 5, "politicas": {},
                "calendario": [], "compras": lineas, "cubrir_con_traslado": [], "alertas": [], "no_encontrados": [],
                "resumen": {"productos": len(lineas), "lineas": len(lineas), "lineas_sucursal": 0, "lineas_bodega": 0,
                            "cantidad": {"unidad": sum(x["cantidad"] for x in lineas) - kg, "kg": kg},
                            "cantidad_directa": {"unidad": 0, "kg": 0}, "cantidad_bodega": {"unidad": 0, "kg": 0},
                            "necesidad_via_bodega": None, "cubiertos_por_bodega": 2, "alertas": 0},
                "filtros_aplicados": {"sucursal": sucursal, "sucursal_por_rol": por_rol, "categoria": q.get("categoria"),
                                      "urgencia": q.get("urgencia")},
                "calculado_en": "2026-10-18T00:20:11Z"})
        return httpx.Response(404, json={"detail": "Not Found"})
