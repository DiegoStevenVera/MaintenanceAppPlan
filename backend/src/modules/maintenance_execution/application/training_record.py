import base64
import re
from datetime import date, datetime, timezone
from typing import Annotated
from uuid import UUID

import anyio
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from modules.maintenance_execution.application.safety_analysis import LIMA, PDF_DIR, _svg_paths
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    MaintenanceActivityRecord,
    MaintenanceTrainingRecord,
)
from modules.maintenance_execution.infrastructure.postgres.report_writer import (
    ReportValidationError,
)
from modules.maintenance_execution.interfaces.schemas import GeneratedReportDTO
from shared_kernel.schemas import UserRole

KINDS = (
    "Inducción",
    "Capacitación",
    "Entrenamiento o reunión de inicio de jornada",
    "Simulacro de emergencia",
)
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
Clock = Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
APP_ROLE_TITLES = {
    "admin",
    "administrador",
    "administrator",
    *(role.value.casefold() for role in UserRole),
}


def default_trainer_role(job_title: str | None) -> str:
    title = (job_title or "").strip()
    return "" if title.casefold() in APP_ROLE_TITLES else title


class Attendee(BaseModel):
    id: UUID
    name: ShortText = ""
    company: ShortText = ""
    identity: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] = ""


class TrainingContent(BaseModel):
    topic: Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)] = ""
    date: date
    kind: int = Field(default=8, ge=6, le=9)
    start_time: Clock = "08:00"
    end_time: Clock = "08:10"
    trainer_role: ShortText = ""
    attendees: list[Attendee] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def unique_attendees(self):
        ids = [attendee.id for attendee in self.attendees]
        identities = [a.identity.casefold() for a in self.attendees if a.identity]
        if len(set(ids)) != len(ids) or len(set(identities)) != len(identities):
            raise ValueError("No se puede registrar dos veces al mismo asistente.")
        return self


class SaveTraining(BaseModel):
    revision: int = Field(ge=1)
    content: TrainingContent


def editable(activity: MaintenanceActivityRecord) -> bool:
    return activity.status == "SCHEDULED" and activity.actual_start_at is None


async def require_training_for_start(session: AsyncSession, activity: MaintenanceActivityRecord):
    if activity.activity_type != "PREVENTIVE" or not settings.preventive_training_required:
        return
    record = await session.get(MaintenanceTrainingRecord, activity.id)
    if record is None or record.generated_at is None:
        raise ReportValidationError(
            "Antes de iniciar, firma y genera el Registro de Entrenamiento."
        )
    return record.generated_at


def metadata(record, activity) -> GeneratedReportDTO | None:
    if record is None or record.generated_at is None:
        return None
    code = re.sub(r"[^A-Za-z0-9._-]+", "-", activity.internal_code)[:100]
    return GeneratedReportDTO(
        id=str(activity.id),
        file_name=f"Registro-Entrenamiento-{code}.pdf",
        file_format="PDF",
        generated_at=record.generated_at,
        download_path=f"{settings.api_v1_prefix}/maintenance-activities/{activity.id}/training-record/pdf",
    )


def _minutes(value: str) -> int:
    hour, minute = map(int, value.split(":"))
    return 60 * hour + minute


def complete_header(content: dict) -> bool:
    return bool(
        content["topic"] and content["trainer_role"] and content["start_time"] < content["end_time"]
    )


def complete_attendee(attendee: dict) -> bool:
    return bool(
        attendee["name"]
        and attendee["company"]
        and re.fullmatch(r"[A-Za-z0-9]{5,20}", attendee["identity"])
    )


def ready(record) -> bool:
    attendees = record.content["attendees"]
    return bool(
        complete_header(record.content)
        and attendees
        and record.signatures.get("trainer")
        and all(complete_attendee(a) and record.signatures.get(a["id"]) for a in attendees)
    )


def apply_changes(record, content: dict):
    if content == record.content:
        return
    old = record.content
    if any(old[key] != content[key] for key in content if key != "attendees"):
        record.signatures = {}
    else:
        previous = {a["id"]: a for a in old["attendees"]}
        keep = {"trainer", *(a["id"] for a in content["attendees"] if previous.get(a["id"]) == a)}
        record.signatures = {key: value for key, value in record.signatures.items() if key in keep}
    record.content = content
    record.revision += 1


def render_training(record) -> str:
    data = record.content
    elapsed = _minutes(data["end_time"]) - _minutes(data["start_time"])
    logo = base64.b64encode((PDF_DIR / "training_record_logo.png").read_bytes()).decode("ascii")
    return (
        Environment(loader=FileSystemLoader(PDF_DIR), autoescape=select_autoescape(["html"]))
        .get_template("training_record.html")
        .render(
            data=data,
            trainer=record.trainer_name,
            date=date.fromisoformat(data["date"]).strftime("%d/%m/%Y"),
            duration=f"{elapsed // 60:02}:{elapsed % 60:02}",
            kinds=KINDS,
            logo=f"data:image/png;base64,{logo}",
            paths={key: _svg_paths(strokes) for key, strokes in record.signatures.items()},
        )
    )


async def generate(record, activity) -> GeneratedReportDTO:
    if record.generated_at is None:
        if not ready(record):
            raise ReportValidationError(
                "Completa los datos y registra todas las firmas antes de generar el PDF."
            )
        from weasyprint import HTML

        html = render_training(record)
        record.pdf = await anyio.to_thread.run_sync(lambda: HTML(string=html).write_pdf())
        record.generated_at = datetime.now(timezone.utc)
    return metadata(record, activity)
