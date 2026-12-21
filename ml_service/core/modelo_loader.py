"""
InventAI/o — ML Service: carga de modelos
INV-20: carga los 3 modelos campeones de Nivel 1 (INV-17) desde archivos
.joblib LOCALES, ya versionados en el repo (models/) -- NO se descargan
de MLflow en runtime. Decisión explícita del usuario al planear esta HU:
el .joblib ya está disponible, así que agregar una dependencia de red al
servidor MLflow compartido (http://172.16.0.147:5000) en cada arranque
del servicio es innecesario y frágil -- MLflow sigue siendo la fuente de
trazabilidad del entrenamiento (nivel1_metadata.json), no el mecanismo
de serving. Ver docs/INV-20-ml-service.md.

INV-20 (fix): carga también nivel1_parametros_features.json (parámetros con
los que se calcularon las features de entrenamiento, ver
notebooks/exportar_parametros_features.py) y verifica que su lista de
features sea la misma de cada paquete: si no coinciden, el servicio no
arranca en vez de predecir con features mal alineadas.
"""
import json
from pathlib import Path

import joblib

RAMAS = ("intermitente", "suave_no_perecedero", "suave_perecedero")
PARAMETROS_FEATURES = "nivel1_parametros_features.json"
# INV-81: el piso estacional (factor y rama); sin el archivo, el servicio no aplica piso
PARAMETROS_TEMPORADA = "nivel1_temporada.json"
# INV-80: los horizontes con modelo propio además del de 15 días. Cada uno trae sus tres ramas y sus parámetros
# (nivel1_h7_*.joblib, nivel1_h7_parametros_features.json); si faltan todos, ese horizonte no se ofrece
HORIZONTES_EXTRA = (7, 30)


def _features_iguales(paquetes: dict, parametros: dict, archivo: str):
    for rama, paquete in paquetes.items():
        if list(paquete["features"]) != list(parametros["features"]):
            raise ValueError(
                f"Las features del modelo '{rama}' no coinciden con {archivo}: "
                f"{paquete['features']} vs {parametros['features']}"
            )


class ModelosHorizonte:
    """INV-80: los modelos de un horizonte con la misma interfaz que ModeloLoader (get, parametros_features,
    parametros_temporada y fecha_entrenamiento), para que el pronóstico de un par no cambie."""

    def __init__(self, horizonte: int, paquetes: dict, parametros_features: dict, parametros_temporada: dict | None,
                 fecha_entrenamiento: str | None):
        self.horizonte = horizonte
        self._paquetes = paquetes
        self.parametros_features = parametros_features
        self.parametros_temporada = parametros_temporada
        self.fecha_entrenamiento = fecha_entrenamiento

    def get(self, rama: str) -> dict:
        if rama not in self._paquetes:
            raise KeyError(f"Rama desconocida o no cargada: {rama}")
        return self._paquetes[rama]

    @property
    def ramas_cargadas(self) -> list:
        return sorted(self._paquetes.keys())


class ModeloLoader:
    def __init__(self, modelos_dir: Path):
        self.modelos_dir = Path(modelos_dir)
        self._paquetes: dict = {}
        self.fecha_entrenamiento: str | None = None
        self.parametros_features: dict | None = None
        self.parametros_temporada: dict | None = None
        self._horizontes: dict = {}

    def cargar_todos(self) -> dict:
        for rama in RAMAS:
            path = self.modelos_dir / f"nivel1_{rama}.joblib"
            if not path.is_file():
                raise FileNotFoundError(
                    f"Falta el modelo de la rama '{rama}': {path} -- "
                    "¿corriste notebooks/exportar_modelos_nivel1.py (INV-17)?"
                )
            self._paquetes[rama] = joblib.load(path)

        metadata_path = self.modelos_dir / "nivel1_metadata.json"
        if metadata_path.is_file():
            metadata = json.loads(metadata_path.read_text())
            self.fecha_entrenamiento = metadata.get("fecha_generacion")

        parametros_path = self.modelos_dir / PARAMETROS_FEATURES
        if not parametros_path.is_file():
            raise FileNotFoundError(
                f"Falta {parametros_path} -- correr notebooks/exportar_parametros_features.py."
            )
        self.parametros_features = json.loads(parametros_path.read_text())
        _features_iguales(self._paquetes, self.parametros_features, PARAMETROS_FEATURES)

        temporada_path = self.modelos_dir / PARAMETROS_TEMPORADA
        self.parametros_temporada = json.loads(temporada_path.read_text()) if temporada_path.is_file() else None

        self._horizontes = {h: m for h in HORIZONTES_EXTRA if (m := self._cargar_horizonte(h)) is not None}
        return self._paquetes

    def _cargar_horizonte(self, horizonte: int) -> ModelosHorizonte | None:
        """INV-80: los modelos de `horizonte` días, o None si no hay ninguno de sus archivos. A medias es un error: el
        servicio no arranca, como cuando falta un modelo de 15 días."""
        nombre = f"nivel1_h{horizonte}"
        archivos = [self.modelos_dir / f"{nombre}_{rama}.joblib" for rama in RAMAS]
        parametros_path = self.modelos_dir / f"{nombre}_parametros_features.json"
        presentes = [a.is_file() for a in [*archivos, parametros_path]]
        if not any(presentes):
            return None
        if not all(presentes):
            faltan = [a.name for a, ok in zip([*archivos, parametros_path], presentes) if not ok]
            raise FileNotFoundError(f"El horizonte de {horizonte} días está incompleto: faltan {faltan}")
        paquetes = {rama: joblib.load(a) for rama, a in zip(RAMAS, archivos)}
        parametros = json.loads(parametros_path.read_text())
        _features_iguales(paquetes, parametros, parametros_path.name)
        distintos = {rama: p["horizonte"] for rama, p in paquetes.items() if p["horizonte"] != horizonte}
        if parametros["horizonte"] != horizonte or distintos:
            raise ValueError(f"El horizonte de {nombre} no es {horizonte}: parámetros {parametros['horizonte']}, paquetes {distintos}")
        metadata_path = self.modelos_dir / f"{nombre}_metadata.json"
        fecha = json.loads(metadata_path.read_text()).get("fecha_generacion") if metadata_path.is_file() else None
        return ModelosHorizonte(horizonte, paquetes, parametros, self.parametros_temporada, fecha)

    @property
    def horizontes(self) -> list:
        """Los horizontes que se pueden pedir: el de 15 días y los que tienen modelo propio (INV-80)."""
        return sorted([self.parametros_features["horizonte"], *self._horizontes])

    def para_horizonte(self, horizonte: int):
        """Los modelos de `horizonte` días (el mismo cargador para el de 15). KeyError si no hay modelo propio."""
        if horizonte == self.parametros_features["horizonte"]:
            return self
        if horizonte not in self._horizontes:
            raise KeyError(f"No hay modelo de {horizonte} días hábiles")
        return self._horizontes[horizonte]

    def get(self, rama: str) -> dict:
        if rama not in self._paquetes:
            raise KeyError(f"Rama desconocida o no cargada: {rama}")
        return self._paquetes[rama]

    @property
    def ramas_cargadas(self) -> list:
        return sorted(self._paquetes.keys())
