"""INV-37 — El historial en memoria, con la interfaz y las reglas de historial.repositorio.HistorialPostgres, para las
pruebas sin Postgres. La de Postgres se prueba contra la base en test_historial_integracion.py."""
import uuid
from datetime import UTC, datetime, timedelta

from historial.repositorio import titulo_de


class HistorialMemoria:
    def __init__(self, retencion_dias: int = 90, falla: Exception | None = None):
        self.retencion_dias, self.falla = retencion_dias, falla
        self.decisiones: list[dict] = []          # todas, en orden: la vigente es la última del usuario
        self.conversaciones: dict[uuid.UUID, dict] = {}
        self.ahora = lambda: datetime.now(UTC)

    def _revisar(self):
        if self.falla is not None:
            raise self.falla

    def _limite(self):
        return self.ahora() - timedelta(days=self.retencion_dias)

    def consentimiento(self, id_usuario):
        self._revisar()
        propias = [d for d in self.decisiones if d["id_usuario"] == id_usuario]
        return None if not propias else {k: propias[-1][k] for k in ("aceptado", "version_aviso", "registrado_en")}

    def acepto(self, id_usuario):
        vigente = self.consentimiento(id_usuario)
        return bool(vigente and vigente["aceptado"])

    def registrar_consentimiento(self, id_usuario, aceptado, version_aviso):
        self._revisar()
        borradas = 0 if aceptado else self.borrar_todas(id_usuario)
        self.decisiones.append({"id_usuario": id_usuario, "aceptado": aceptado, "version_aviso": version_aviso,
                                "registrado_en": self.ahora()})
        return self.consentimiento(id_usuario), borradas

    def es_suya(self, id_usuario, id_conversacion):
        self._revisar()
        c = self.conversaciones.get(id_conversacion)
        return c is not None and c["id_usuario"] == id_usuario

    def guardar_turno(self, id_usuario, id_conversacion, pregunta, respuesta, bloques, respaldo):
        self._revisar()
        ahora = self.ahora()
        c = self.conversaciones.setdefault(id_conversacion, {"id": id_conversacion, "id_usuario": id_usuario,
                                                              "titulo": titulo_de(pregunta), "creada_en": ahora,
                                                              "mensajes": []})
        if c["id_usuario"] != id_usuario:
            raise PermissionError("la conversación es de otro usuario")
        c["actualizada_en"] = ahora
        c["mensajes"] += [{"rol": "usuario", "texto": pregunta, "bloques": [], "respaldo": False, "creado_en": ahora},
                          {"rol": "agente", "texto": respuesta, "bloques": list(bloques), "respaldo": respaldo,
                           "creado_en": ahora}]

    def _vigentes(self, c):
        return [m for m in c["mensajes"] if m["creado_en"] >= self._limite()]

    def listar(self, id_usuario):
        self._revisar()
        filas = [{"id": c["id"], "titulo": c["titulo"], "creada_en": c["creada_en"],
                  "actualizada_en": c["actualizada_en"], "mensajes": len(self._vigentes(c))}
                 for c in self.conversaciones.values() if c["id_usuario"] == id_usuario and self._vigentes(c)]
        return sorted(filas, key=lambda f: f["actualizada_en"], reverse=True)

    def mensajes(self, id_usuario, id_conversacion):
        self._revisar()
        c = self.conversaciones.get(id_conversacion)
        if c is None or c["id_usuario"] != id_usuario or not self._vigentes(c):
            return None
        return {**{k: c[k] for k in ("id", "titulo", "creada_en", "actualizada_en")}, "mensajes": self._vigentes(c)}

    def borrar(self, id_usuario, id_conversacion):
        self._revisar()
        if not self.es_suya(id_usuario, id_conversacion):
            return False
        del self.conversaciones[id_conversacion]
        return True

    def borrar_todas(self, id_usuario):
        self._revisar()
        propias = [k for k, c in self.conversaciones.items() if c["id_usuario"] == id_usuario]
        for k in propias:
            del self.conversaciones[k]
        return len(propias)

    def borrar_vencidos(self):
        self._revisar()
        mensajes = 0
        for c in self.conversaciones.values():
            antes = len(c["mensajes"])
            c["mensajes"] = self._vigentes(c)
            mensajes += antes - len(c["mensajes"])
        vacias = [k for k, c in self.conversaciones.items() if not c["mensajes"]]
        for k in vacias:
            del self.conversaciones[k]
        return mensajes, len(vacias)
