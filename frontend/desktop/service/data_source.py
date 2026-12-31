"""Per-computer source settings, never written into the shared workbook."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal, Optional
from zipfile import BadZipFile

from pydantic import BaseModel
from openpyxl.utils.exceptions import InvalidFileException
from store import ExcelStore

SOURCE_ERRORS = (OSError, ValueError, TypeError, StopIteration, BadZipFile, InvalidFileException)


class DataSettings(BaseModel):
    mode: Literal["local", "shared"]
    folder: Optional[str] = None
    writable: bool = False


class DataSource:
    def __init__(self, root: Path, writable: bool, config_path: Optional[Path], local_root: Optional[Path] = None, force_root: bool = False):
        self.local_root = (local_root or root).resolve()
        self.config_path = config_path
        root = root.resolve()
        self.settings = DataSettings(mode="local" if root == self.local_root else "shared", folder=str(root), writable=writable)
        self.warning = None
        restored = False
        if config_path and config_path.exists() and not force_root:
            try:
                self.settings = DataSettings.model_validate_json(config_path.read_text(encoding="utf-8"))
                self.settings = self.normalize(self.settings)
                restored = True
            except (OSError, ValueError):
                self.warning = "No se pudo leer la configuración guardada. Selecciona una fuente de datos."
                self.settings = DataSettings(mode="local", folder=str(self.local_root), writable=False)
                restored = True
        # A missing previously configured shared workbook must never be recreated on startup.
        self.store = ExcelStore(Path(self.settings.folder), self.settings.writable, initialize=(not restored and self.settings.mode == "local") or force_root)

    def normalize(self, settings: DataSettings) -> DataSettings:
        if settings.mode == "local":
            return DataSettings(mode="local", folder=str(self.local_root), writable=settings.writable)
        if not settings.folder or not Path(settings.folder).is_absolute():
            raise ValueError("Selecciona una carpeta absoluta sincronizada en este equipo.")
        return DataSettings(mode="shared", folder=str(Path(settings.folder).resolve()), writable=settings.writable)

    def inspect(self, settings: DataSettings):
        normalized = self.normalize(settings)
        folder = Path(normalized.folder)
        store = ExcelStore(folder, normalized.writable, initialize=False)
        result = {**normalized.model_dump(), "path": str(store.path), "exists": False, "revision": None, "readable": False, "write_available": False, "issue": None}
        if not folder.is_dir():
            result["issue"] = "La carpeta no está disponible en este equipo."
            return result
        result["exists"] = store.path.is_file()
        if result["exists"]:
            try:
                result["revision"], _ = store.read()
                result["readable"] = True
            except SOURCE_ERRORS:
                result["issue"] = "El Excel no se puede leer o no pertenece a la prueba Desktop."
                return result
        elif not normalized.writable:
            result["issue"] = "No se encontró DESKTOP-POC.xlsx. Espera la sincronización con la estación escritora."
            return result
        if normalized.writable:
            try:
                if result["exists"]:
                    with store.path.open("rb+"):
                        pass
                # Probe folder permissions without replacing or editing the workbook.
                with NamedTemporaryFile(dir=folder, prefix=".desktop-poc-check-", suffix=".tmp"):
                    pass
                result["write_available"] = True
            except OSError:
                result["issue"] = "No se pudo obtener permiso de escritura local. Revisa permisos o el archivo abierto."
        return result

    def current(self):
        return {**self.settings.model_dump(), "path": str(self.store.path), "local_folder": str(self.local_root), "warning": self.warning}

    def apply(self, settings: DataSettings, initialize: bool):
        normalized = self.normalize(settings)
        if normalized.mode == "local" and not self.local_root.exists() and normalized.writable and initialize:
            self.local_root.mkdir(parents=True, exist_ok=True)
        checked = self.inspect(normalized)
        if checked["issue"]:
            raise ValueError(checked["issue"])
        if not checked["exists"] and not (normalized.writable and initialize):
            raise ValueError("El libro no existe. Confirma la creación de un libro de prueba nuevo.")
        candidate = ExcelStore(Path(normalized.folder), normalized.writable, initialize=initialize)
        candidate.read()
        if self.config_path:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.config_path.parent, suffix=".tmp", delete=False) as temp:
                path = Path(temp.name)
                try:
                    temp.write(normalized.model_dump_json())
                    temp.flush()
                    os.fsync(temp.fileno())
                except Exception:
                    temp.close()
                    path.unlink(missing_ok=True)
                    raise
            try:
                os.replace(path, self.config_path)
            finally:
                path.unlink(missing_ok=True)
        self.store = candidate
        self.settings = normalized
        self.warning = None
        return self.current()
