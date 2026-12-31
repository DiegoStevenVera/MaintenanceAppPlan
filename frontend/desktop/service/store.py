"""Synthetic, single-writer Excel proof of concept. Never open operational workbooks."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4
import os

from openpyxl import Workbook, load_workbook
import portalocker

SCHEMA = "20261225_0044-poc"
HEADERS = {
    "maintenance_activities": ("id", "activity_type", "status", "title", "internal_code", "sap_order", "created_at", "updated_at"),
    "maintenance_reports": ("id", "maintenance_activity_id", "report_kind", "report_number", "status", "created_at", "updated_at"),
    "report_versions": ("id", "maintenance_report_id", "version_number", "document_status", "summary", "created_at", "updated_at"),
}


class Conflict(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def text_cell(sheet, row, column, value):
    if value is not None:
        cell = sheet.cell(row, column, value)
        if isinstance(value, str):
            cell.data_type = "s"  # Never interpret user-entered text as an Excel formula.


class ExcelStore:
    def __init__(self, root: Path, writable: bool, initialize: bool = True):
        self.root = root
        self.path = root / "DESKTOP-POC.xlsx"
        self.writable = writable
        if writable and initialize:
            root.mkdir(parents=True, exist_ok=True)
            with self.lock():
                if not self.path.exists():
                    self.write(0, {table: [] for table in HEADERS})

    def lock(self):
        return portalocker.Lock(str(self.root / ".desktop-poc.lock"), timeout=5)

    def read(self):
        book = load_workbook(self.path, read_only=True, data_only=False)
        try:
            if set(book.sheetnames) != {"_meta", *HEADERS} or book["_meta"]["A1"].value != SCHEMA:
                raise ValueError("No es un libro de prueba compatible.")
            revision = book["_meta"]["B1"].value
            if type(revision) is not int or revision < 0:
                raise ValueError("Revisión inválida del libro.")
            result = {}
            for table, headers in HEADERS.items():
                rows = book[table].iter_rows(values_only=True)
                if tuple(next(rows)) != headers:
                    raise ValueError(f"Columnas incompatibles: {table}")
                result[table] = [dict(zip(headers, row)) for row in rows if any(v is not None for v in row)]
            validate(result)
            return revision, result
        finally:
            book.close()

    def write(self, revision, data):
        validate(data)
        book = Workbook()
        book.active.title = "_meta"
        book.active.append([SCHEMA, revision])
        for table, headers in HEADERS.items():
            sheet = book.create_sheet(table)
            sheet.append(headers)
            sheet.freeze_panes = "A2"
            for index, row in enumerate(data[table], 2):
                for number, key in enumerate(headers, 1):
                    text_cell(sheet, index, number, row[key])
            sheet.auto_filter.ref = sheet.dimensions
        # Same-directory replacement is atomic on the local filesystem, not a cloud transaction.
        with NamedTemporaryFile(dir=self.root, suffix=".xlsx", delete=False) as temp:
            path = Path(temp.name)
        try:
            book.save(path)
            # Windows FlushFileBuffers requires a writable file handle.
            with path.open("rb+") as file:
                os.fsync(file.fileno())
            os.replace(path, self.path)
        finally:
            path.unlink(missing_ok=True)
            book.close()

    def add_report(self, expected_revision, activity_id, title, kind, sap, summary):
        if not self.writable:
            raise PermissionError("Esta estación está en modo consulta.")
        with self.lock():
            revision, data = self.read()
            existing = next((r for r in data["maintenance_activities"] if r["id"] == activity_id), None)
            if existing:
                report = next(r for r in data["maintenance_reports"] if r["maintenance_activity_id"] == activity_id)
                version = next(v for v in data["report_versions"] if v["maintenance_report_id"] == report["id"])
                if (existing["title"], existing["activity_type"], existing["sap_order"], version["summary"]) == (title, kind, sap, summary):
                    return revision, activity_id
                raise Conflict("El identificador ya corresponde a otro contenido.")
            if revision != expected_revision:
                raise Conflict("El libro cambió. Actualiza la lista y revisa el borrador antes de guardar.")
            stamp = now()
            report_id = str(uuid4())
            common = {"created_at": stamp, "updated_at": stamp}
            data["maintenance_activities"].append(dict(id=activity_id, activity_type=kind, status="SCHEDULED", title=title, internal_code=f"POC-{activity_id}", sap_order=sap, **common))
            data["maintenance_reports"].append(dict(id=report_id, maintenance_activity_id=activity_id, report_kind=kind, report_number=1, status="DRAFT", **common))
            data["report_versions"].append(dict(id=str(uuid4()), maintenance_report_id=report_id, version_number=1, document_status="DRAFT", summary=summary, **common))
            self.write(revision + 1, data)
            return revision + 1, activity_id


def validate(data):
    ids = {}
    for table, headers in HEADERS.items():
        ids[table] = set()
        for row in data[table]:
            if set(row) != set(headers):
                raise ValueError(f"Columnas inválidas en {table}")
            key = str(UUID(row["id"]))
            if key in ids[table]:
                raise ValueError(f"Identificador duplicado en {table}")
            ids[table].add(key)
    if any(r["maintenance_activity_id"] not in ids["maintenance_activities"] for r in data["maintenance_reports"]):
        raise ValueError("Reporte sin actividad padre.")
    if any(r["maintenance_report_id"] not in ids["maintenance_reports"] for r in data["report_versions"]):
        raise ValueError("Versión sin reporte padre.")
    for table, columns in (("maintenance_activities", ("internal_code",)), ("maintenance_reports", ("maintenance_activity_id", "report_kind", "report_number")), ("report_versions", ("maintenance_report_id", "version_number"))):
        keys = [tuple(row[column] for column in columns) for row in data[table]]
        if len(keys) != len(set(keys)):
            raise ValueError(f"Clave duplicada en {table}")
