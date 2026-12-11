import base64
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

import anyio
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from modules.identity_access.infrastructure.postgres.models import UserRecord
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    MaintenanceActivityAssignmentRecord,
    MaintenanceActivityRecord,
    MaintenanceATSRecord,
    MaintenanceATSTemplateRecord,
)
from modules.maintenance_execution.infrastructure.postgres.report_writer import (
    ReportValidationError,
    SIGNALING_MAINTENANCE_WORK_AREA_ID,
)
from modules.maintenance_execution.interfaces.schemas import GeneratedReportDTO

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
OPTIONS = {
    "requirements": (
        "Permiso de trabajo",
        "Procedimiento específico",
        "Capacitación específica.",
        "PETAR",
        "PPRE",
        "SDS",
    ),
    "ppe": (
        "Botas dieléctricas",
        "Casco de seguridad",
        "Lentes de seguridad",
        "Chaleco reflectivo",
        "Guantes Anticorte",
        "Linterna",
        "Respirador con filtro de polvo",
        "Protección auditiva",
        "Arnés y línea de anclaje",
        "Barbiquejo",
        "Otros",
    ),
    "collective": (
        "Barandas rígidas",
        "Conos",
        "Barra retráctil",
        "Radio de comunicación",
        "Otros",
    ),
}
PDF_DIR = Path(__file__).parent.parent / "infrastructure" / "pdf_templates"
LIMA = ZoneInfo("America/Lima")
MAX_PARTICIPANTS = 12
HAZARD_SLOTS = 4


class HazardRow(BaseModel):
    hazard: Label
    risk: Label
    consequence: Label
    control: Label


class TaskRow(BaseModel):
    task: Label
    hazards: list[HazardRow] = Field(min_length=1, max_length=HAZARD_SLOTS)

    @model_validator(mode="before")
    @classmethod
    def legacy_hazard(cls, value):
        if isinstance(value, dict) and "hazards" not in value and "hazard" in value:
            return {
                "task": value.get("task"),
                "hazards": [{key: value.get(key) for key in HazardRow.model_fields}],
            }
        return value


class ATSContent(BaseModel):
    task: Label
    location: Label
    rows: list[TaskRow] = Field(min_length=1, max_length=30)
    requirements: list[str] = Field(default_factory=list, max_length=12)
    ppe: list[str] = Field(default_factory=list, max_length=12)
    collective: list[str] = Field(default_factory=list, max_length=12)
    other_ppe: str = Field(default="", max_length=120)
    other_collective: str = Field(default="", max_length=120)
    participants: list[str] = Field(default_factory=list, max_length=MAX_PARTICIPANTS)
    reviewed: bool = False

    @model_validator(mode="after")
    def valid_choices(self):
        for field, choices in OPTIONS.items():
            values = getattr(self, field)
            if len(values) != len(set(values)) or not set(values) <= set(choices):
                raise ValueError("Hay opciones de protección o requisitos no reconocidos.")
        if len(self.participants) != len(set(self.participants)):
            raise ValueError("Hay participantes duplicados.")
        return self


class SaveATSRequest(BaseModel):
    revision: int = Field(ge=1)
    content: ATSContent


class Point(BaseModel):
    x: float = Field(ge=-10000, le=10000, allow_inf_nan=False)
    y: float = Field(ge=-10000, le=10000, allow_inf_nan=False)


Stroke = Annotated[list[Point], Field(min_length=1, max_length=2048)]


class SignATSRequest(BaseModel):
    revision: int = Field(ge=1)
    participant_id: str | None = Field(default=None, max_length=80)
    strokes: list[Stroke] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def valid_signature(self):
        points = {(p.x, p.y) for stroke in self.strokes for p in stroke}
        if len(points) < 2 or sum(map(len, self.strokes)) > 5000:
            raise ValueError("Dibuja una firma válida.")
        return self


def _fmt_time(value: datetime) -> str:
    return value.astimezone(LIMA).strftime("%H:%M")


def _svg_paths(strokes: list) -> list[str]:
    points = [point for stroke in strokes for point in stroke]
    min_x, min_y = min(p["x"] for p in points), min(p["y"] for p in points)
    span_x = max(p["x"] for p in points) - min_x
    span_y = max(p["y"] for p in points) - min_y
    scale = min(150 / max(span_x, 1), 32 / max(span_y, 1))
    return [
        " ".join(
            f"{'M' if idx == 0 else 'L'} {5 + (p['x'] - min_x) * scale:.2f} {4 + (p['y'] - min_y) * scale:.2f}"
            for idx, p in enumerate(stroke)
        )
        for stroke in strokes
    ]


def render_ats(content: dict, signatures: dict, started_at: datetime) -> str:
    def signature(saved):
        return {
            **saved,
            "time": _fmt_time(datetime.fromisoformat(saved["time"])),
            "paths": _svg_paths(saved["strokes"]),
        }

    rows = [TaskRow.model_validate(row).model_dump() for row in content["rows"]]
    # Revision 06 has three task blocks on the front and four on the back.
    front_slots, back_slots = 3, 4
    pages = [rows[:front_slots] + [None] * max(0, front_slots - len(rows))]
    for start in range(front_slots, max(len(rows), front_slots + 1), back_slots):
        page = rows[start : start + back_slots]
        pages.append(page + [None] * (back_slots - len(page)))
    participants = [signature(signatures["participants"][id_]) for id_ in content["participants"]]
    logo = PDF_DIR / "safety_analysis_logo.jpg"
    logo_uri = "data:image/jpeg;base64," + base64.b64encode(logo.read_bytes()).decode()
    return (
        Environment(loader=FileSystemLoader(PDF_DIR), autoescape=select_autoescape(["html"]))
        .get_template("safety_analysis.html")
        .render(
            content=content,
            options=OPTIONS,
            date=started_at.astimezone(LIMA).strftime("%d/%m/%Y"),
            start_time=_fmt_time(started_at),
            supervisor=signature(signatures["supervisor"]),
            participants=participants,
            pages=pages,
            hazard_slots=HAZARD_SLOTS,
            logo=logo_uri,
        )
    )


async def require_generated_for_start(
    session: AsyncSession, activity: MaintenanceActivityRecord, user_id: str, started_at: datetime
) -> datetime:
    if activity.activity_type != "PREVENTIVE":
        return started_at
    ats = await session.get(MaintenanceATSRecord, activity.id)
    if ats is None and not settings.preventive_ats_required:
        return started_at
    if ats is None or ats.generated_at is None:
        raise ReportValidationError("Antes de iniciar, firma y genera el ATS de esta actividad.")
    if ats.is_sample and settings.environment != "dev":
        raise ReportValidationError("Un ATS de prueba no autoriza iniciar un mantenimiento.")
    if ats.signatures.get("supervisor", {}).get("id") != user_id:
        raise ReportValidationError("Debe iniciar el supervisor o ingeniero que firmó el ATS.")
    return datetime.now(timezone.utc)


def _content_ready(content: dict) -> bool:
    return (
        bool(content.get("reviewed"))
        and bool(content.get("participants"))
        and bool(content.get("rows"))
        and ("Otros" not in content.get("ppe", []) or bool(content.get("other_ppe", "").strip()))
        and (
            "Otros" not in content.get("collective", [])
            or bool(content.get("other_collective", "").strip())
        )
    )


def _ensure_signed(ats: MaintenanceATSRecord) -> None:
    if not _content_ready(ats.content):
        raise ReportValidationError("Completa y revisa el ATS antes de generarlo.")
    saved = ats.signatures
    if set(saved.get("participants", {})) != set(ats.content["participants"]):
        raise ReportValidationError("Faltan firmas del personal ejecutante en el ATS.")
    if not saved.get("supervisor", {}).get("id"):
        raise ReportValidationError("Falta la firma del supervisor o ingeniero a cargo.")


def metadata(
    ats: MaintenanceATSRecord, activity: MaintenanceActivityRecord
) -> GeneratedReportDTO | None:
    if ats.generated_at is None:
        return None
    safe_code = re.sub(r"[^A-Za-z0-9._-]+", "-", activity.internal_code)[:100]
    return GeneratedReportDTO(
        id=str(activity.id),
        file_name=f"ATS-{safe_code}.pdf",
        file_format="PDF",
        generated_at=ats.generated_at,
        download_path=f"{settings.api_v1_prefix}/maintenance-activities/{activity.id}/safety-analysis/pdf",
    )


class SafetyAnalysisService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def activity(self, id_: UUID, *, lock: bool = False):
        query = select(MaintenanceActivityRecord).where(
            MaintenanceActivityRecord.id == id_,
            MaintenanceActivityRecord.activity_type == "PREVENTIVE",
        )
        return await self.session.scalar(query.with_for_update() if lock else query)

    async def candidates(self, activity_id: UUID):
        assigned = select(MaintenanceActivityAssignmentRecord.user_id).where(
            MaintenanceActivityAssignmentRecord.maintenance_activity_id == activity_id
        )
        return (
            await self.session.scalars(
                select(UserRecord)
                .where(
                    UserRecord.is_active.is_(True),
                    UserRecord.role.in_(("MAINTENANCE_ENGINEER", "COORDINATOR", "ADMINISTRATOR")),
                    or_(
                        UserRecord.work_area_id == SIGNALING_MAINTENANCE_WORK_AREA_ID,
                        UserRecord.id.in_(assigned),
                    ),
                )
                .order_by(UserRecord.name, UserRecord.id)
            )
        ).all()

    async def view(self, activity, ats) -> dict:
        editable = (
            activity.status == "SCHEDULED"
            and activity.actual_start_at is None
            and not (ats and ats.started_at)
        )
        candidates = await self.candidates(activity.id) if editable and ats else []
        saved = ats.signatures if ats else {}
        signed = {id_: value["time"] for id_, value in saved.get("participants", {}).items()}
        supervisor = saved.get("supervisor")
        ready = False
        if editable and ats and (not ats.is_sample or settings.environment == "dev"):
            try:
                _ensure_signed(ats)
                ready = True
            except ReportValidationError:
                pass
        return {
            "required": editable and (settings.preventive_ats_required or ats is not None),
            "editable": editable,
            "ready": ready,
            "revision": ats.revision if ats else None,
            "is_sample": ats.is_sample if ats else False,
            "content": ATSContent.model_validate(ats.content).model_dump() if ats else None,
            "options": OPTIONS,
            "candidates": [
                {"id": u.id, "name": u.name, "role": u.job_title or u.role_label}
                for u in candidates
            ],
            "signed": signed,
            "supervisor": (
                {k: supervisor[k] for k in ("id", "name", "time")} if supervisor else None
            ),
            "started_at": ats.started_at if ats else None,
            "document": metadata(ats, activity) if ats else None,
        }

    @staticmethod
    def ensure_editable(activity, ats=None, revision=None):
        if activity.status != "SCHEDULED" or activity.actual_start_at or (ats and ats.started_at):
            raise ReportValidationError("El ATS solo se puede preparar antes de iniciar.")
        if ats and revision is not None and revision != ats.revision:
            raise ReportValidationError("El ATS cambió. Recarga el formulario antes de continuar.")

    async def prepare(self, activity):
        ats = await self.session.get(MaintenanceATSRecord, activity.id)
        self.ensure_editable(activity, ats)
        if ats:
            return ats
        template = await self.session.scalar(
            select(MaintenanceATSTemplateRecord)
            .where(
                MaintenanceATSTemplateRecord.maintenance_template_id
                == activity.maintenance_template_id
            )
            .order_by(MaintenanceATSTemplateRecord.revision.desc())
            .limit(1)
        )
        if template is None and settings.environment != "dev":
            raise ReportValidationError("No existe un modelo ATS aprobado para esta actividad.")
        assigned = set(
            await self.session.scalars(
                select(MaintenanceActivityAssignmentRecord.user_id).where(
                    MaintenanceActivityAssignmentRecord.maintenance_activity_id == activity.id
                )
            )
        )
        selected = [user.id for user in await self.candidates(activity.id) if user.id in assigned]
        defaults = (
            template.content
            if template
            else {
                "rows": [
                    {
                        "task": "Actividad simulada para verificar el formulario",
                        "hazard": "Dato de prueba",
                        "risk": "Dato de prueba",
                        "consequence": "Dato de prueba",
                        "control": "Dato de prueba: no usar para autorizar trabajo real",
                    }
                ]
            }
        )
        content = ATSContent.model_validate(
            {
                **defaults,
                "task": activity.title[:240],
                "location": (activity.location_path_snapshot or "Por confirmar")[:240],
                "participants": selected if len(selected) <= MAX_PARTICIPANTS else [],
                "reviewed": False,
            }
        )
        ats = MaintenanceATSRecord(
            activity_id=activity.id,
            template_revision=template.revision if template else None,
            is_sample=template is None,
            revision=1,
            content=content.model_dump(),
            signatures={},
        )
        self.session.add(ats)
        await self.session.flush()
        return ats

    async def save(self, activity, ats, request: SaveATSRequest):
        self.ensure_editable(activity, ats, request.revision)
        if not set(request.content.participants) <= {
            u.id for u in await self.candidates(activity.id)
        }:
            raise ReportValidationError("Hay participantes que no están disponibles para el ATS.")
        updated = request.content.model_dump()
        if updated != ATSContent.model_validate(ats.content).model_dump():
            ats.content = updated
            ats.signatures = {}
            ats.revision += 1

    async def sign(self, activity, ats, request: SignATSRequest, actor_id: str):
        self.ensure_editable(activity, ats, request.revision)
        if not _content_ready(ats.content):
            raise ReportValidationError("Guarda y revisa los datos y el personal antes de firmar.")
        if (
            request.participant_id is not None
            and request.participant_id not in ats.content["participants"]
        ):
            raise ReportValidationError("La persona no forma parte del ATS.")
        user = await self.session.get(UserRecord, request.participant_id or actor_id)
        if user is None or not user.is_active:
            raise ReportValidationError("La persona que firma ya no está disponible.")
        signature = {
            "id": user.id,
            "name": user.name,
            "role": user.job_title or user.role_label,
            "time": datetime.now(timezone.utc).isoformat(),
            "strokes": [[p.model_dump() for p in stroke] for stroke in request.strokes],
        }
        saved = {**ats.signatures}
        if request.participant_id is None:
            saved["supervisor"] = signature
        else:
            saved["participants"] = {
                **saved.get("participants", {}),
                request.participant_id: signature,
            }
        ats.signatures = saved
        ats.revision += 1

    async def generate(self, activity, ats, *, allow_draft: bool = False) -> GeneratedReportDTO:
        if ats.generated_at is None:
            first_stamp = ats.started_at is None
            if first_stamp:
                self.ensure_editable(activity, ats)
                if not allow_draft:
                    raise ReportValidationError(
                        "Genera el ATS firmado desde el detalle preventivo."
                    )
                if ats.is_sample and settings.environment != "dev":
                    raise ReportValidationError(
                        "No se puede generar un ATS de prueba fuera de DEV."
                    )
                _ensure_signed(ats)
                stamped_at = datetime.now(timezone.utc)
                html = render_ats(ats.content, ats.signatures, stamped_at)
            else:
                # Old ATS entries that were frozen at work start use their original snapshot.
                stamped_at, html = ats.started_at, ats.frozen_html
            if not html:
                raise ReportValidationError("No se encontró el contenido firmado del ATS.")
            from weasyprint import HTML

            pdf = await anyio.to_thread.run_sync(lambda: HTML(string=html).write_pdf())
            ats.started_at = stamped_at
            ats.frozen_html = html
            ats.pdf = pdf
            ats.generated_at = stamped_at if first_stamp else datetime.now(timezone.utc)
            await self.session.flush()
        document = metadata(ats, activity)
        assert document is not None
        return document
