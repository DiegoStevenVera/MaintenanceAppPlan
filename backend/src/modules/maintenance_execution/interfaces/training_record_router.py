from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from app.config import settings
from app.database import uses_postgres
from modules.identity_access.infrastructure.postgres.models import UserRecord
from modules.maintenance_execution.application.safety_analysis import (
    LIMA,
    SafetyAnalysisService,
    SignATSRequest,
)
from modules.maintenance_execution.application.training_record import (
    SaveTraining,
    TrainingContent,
    apply_changes,
    complete_attendee,
    complete_header,
    default_trainer_role,
    editable,
    generate,
    metadata,
    ready,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    MaintenanceTrainingRecord,
)
from modules.maintenance_execution.infrastructure.postgres.report_writer import (
    ReportValidationError,
)
from modules.maintenance_execution.interfaces.safety_analysis_router import CurrentUser, Session

router = APIRouter(
    prefix="/maintenance-activities/{activity_id}/training-record", tags=["maintenance"]
)


async def context(activity_id, session, *, lock=False):
    if not uses_postgres():
        raise HTTPException(404, "Registro de Entrenamiento no disponible.")
    activity = await SafetyAnalysisService(session).activity(activity_id, lock=lock)
    if activity is None:
        raise HTTPException(404, "No se encontró una actividad preventiva.")
    return activity, await session.get(MaintenanceTrainingRecord, activity_id)


def view(activity, record, user):
    can_edit = editable(activity) and (
        record is None or (record.trainer_id == user.id and record.generated_at is None)
    )
    return {
        "required": settings.preventive_training_required and editable(activity),
        "editable": can_edit,
        "trainer": record.trainer_name if record else None,
        "content": record.content if record and can_edit else None,
        "revision": record.revision if record and can_edit else None,
        "signed": list(record.signatures) if record and can_edit else [],
        "ready": ready(record) if record and can_edit else False,
        "document": metadata(record, activity),
    }


def require_owner(activity, record, user, revision=None):
    if record is None:
        raise HTTPException(404, "Primero prepara el Registro de Entrenamiento.")
    if record.trainer_id != user.id:
        raise HTTPException(403, "Solo el capacitador que preparó el registro puede completarlo.")
    if not editable(activity) or record.generated_at is not None:
        raise HTTPException(422, "Este registro ya no se puede modificar.")
    if revision is not None and revision != record.revision:
        raise HTTPException(409, "El registro cambió. Vuelve a abrirlo antes de continuar.")


@router.get("")
async def get_training(activity_id: UUID, user: CurrentUser, session: Session):
    activity, record = await context(activity_id, session)
    return view(activity, record, user)


@router.post("")
async def prepare_training(activity_id: UUID, user: CurrentUser, session: Session):
    activity, record = await context(activity_id, session, lock=True)
    if record is None:
        if not editable(activity):
            raise HTTPException(422, "El registro se prepara antes de iniciar el mantenimiento.")
        trainer = await session.get(UserRecord, user.id)
        content = TrainingContent(
            date=datetime.now(LIMA).date(),
            trainer_role=default_trainer_role(trainer.job_title),
        )
        record = MaintenanceTrainingRecord(
            activity_id=activity.id,
            trainer_id=user.id,
            trainer_name=user.name,
            revision=1,
            content=content.model_dump(mode="json"),
            signatures={},
        )
        session.add(record)
        await session.commit()
    return view(activity, record, user)


@router.put("")
async def save_training(
    activity_id: UUID, payload: SaveTraining, user: CurrentUser, session: Session
):
    activity, record = await context(activity_id, session, lock=True)
    require_owner(activity, record, user, payload.revision)
    apply_changes(record, payload.content.model_dump(mode="json"))
    await session.commit()
    return view(activity, record, user)


@router.post("/sign")
async def sign_training(
    activity_id: UUID, payload: SignATSRequest, user: CurrentUser, session: Session
):
    activity, record = await context(activity_id, session, lock=True)
    require_owner(activity, record, user, payload.revision)
    if not complete_header(record.content):
        raise HTTPException(422, "Completa el tema, cargo y horario antes de firmar.")
    if payload.participant_id is not None:
        attendee = next(
            (a for a in record.content["attendees"] if a["id"] == payload.participant_id), None
        )
        if attendee is None or not complete_attendee(attendee):
            raise HTTPException(
                422, "Completa el nombre, empresa y documento del asistente antes de firmar."
            )
    key = payload.participant_id or "trainer"
    record.signatures = {
        **record.signatures,
        key: [[p.model_dump() for p in stroke] for stroke in payload.strokes],
    }
    record.revision += 1
    await session.commit()
    return view(activity, record, user)


@router.post("/generate-pdf")
async def generate_training(activity_id: UUID, user: CurrentUser, session: Session):
    activity, record = await context(activity_id, session, lock=True)
    if document := metadata(record, activity):
        return document
    require_owner(activity, record, user)
    try:
        document = await generate(record, activity)
    except ReportValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    await session.commit()
    return document


@router.get("/pdf")
async def download_training(activity_id: UUID, user: CurrentUser, session: Session):
    activity, record = await context(activity_id, session)
    document = metadata(record, activity)
    if document is None:
        raise HTTPException(404, "Todavía no se ha generado el Registro de Entrenamiento.")
    data = await session.scalar(
        select(MaintenanceTrainingRecord.pdf).where(
            MaintenanceTrainingRecord.activity_id == activity_id
        )
    )
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{document.file_name}"',
            "Cache-Control": "private, no-store",
        },
    )
