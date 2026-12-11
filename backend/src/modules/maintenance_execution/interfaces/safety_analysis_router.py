from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session, uses_postgres
from modules.identity_access.interfaces.dependencies import get_current_user
from modules.identity_access.interfaces.schemas import UserDTO
from modules.maintenance_execution.application.safety_analysis import (
    SafetyAnalysisService,
    SaveATSRequest,
    SignATSRequest,
    metadata,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import MaintenanceATSRecord
from modules.maintenance_execution.infrastructure.postgres.report_writer import (
    ReportValidationError,
)
from modules.maintenance_execution.interfaces.schemas import GeneratedReportDTO

router = APIRouter(
    prefix="/maintenance-activities/{activity_id}/safety-analysis", tags=["maintenance"]
)
Session = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[UserDTO, Depends(get_current_user)]


async def context(activity_id: UUID, session: AsyncSession, *, lock=False, needs_ats=False):
    if not uses_postgres():
        raise HTTPException(404, "ATS no disponible.")
    service = SafetyAnalysisService(session)
    activity = await service.activity(activity_id, lock=lock)
    if activity is None:
        raise HTTPException(404, "No se encontró una actividad preventiva.")
    ats = await session.get(MaintenanceATSRecord, activity_id)
    if needs_ats and ats is None:
        raise HTTPException(404, "El ATS aún no está preparado.")
    return service, activity, ats


@router.get("")
async def get_safety_analysis(activity_id: UUID, user: CurrentUser, session: Session):
    service, activity, ats = await context(activity_id, session)
    return await service.view(activity, ats)


@router.post("")
async def prepare_safety_analysis(activity_id: UUID, user: CurrentUser, session: Session):
    service, activity, _ = await context(activity_id, session, lock=True)
    try:
        ats = await service.prepare(activity)
        result = await service.view(activity, ats)
        await session.commit()
        return result
    except ReportValidationError as exc:
        await session.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.put("")
async def save_safety_analysis(
    activity_id: UUID, payload: SaveATSRequest, user: CurrentUser, session: Session
):
    service, activity, ats = await context(activity_id, session, lock=True, needs_ats=True)
    try:
        await service.save(activity, ats, payload)
        result = await service.view(activity, ats)
        await session.commit()
        return result
    except ReportValidationError as exc:
        await session.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/sign")
async def sign_safety_analysis(
    activity_id: UUID, payload: SignATSRequest, user: CurrentUser, session: Session
):
    service, activity, ats = await context(activity_id, session, lock=True, needs_ats=True)
    try:
        await service.sign(activity, ats, payload, user.id)
        result = await service.view(activity, ats)
        await session.commit()
        return result
    except ReportValidationError as exc:
        await session.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/generate-pdf", response_model=GeneratedReportDTO)
async def generate_safety_analysis_pdf(activity_id: UUID, user: CurrentUser, session: Session):
    service, activity, ats = await context(activity_id, session, lock=True, needs_ats=True)
    try:
        result = await service.generate(activity, ats, allow_draft=True)
        await session.commit()
        return result
    except ReportValidationError as exc:
        await session.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.get("/pdf")
async def download_safety_analysis_pdf(activity_id: UUID, user: CurrentUser, session: Session):
    _, activity, ats = await context(activity_id, session, needs_ats=True)
    document = metadata(ats, activity)
    if document is None:
        raise HTTPException(404, "Todavía no se ha generado el PDF del ATS.")
    data = await session.scalar(
        select(MaintenanceATSRecord.pdf).where(MaintenanceATSRecord.activity_id == activity_id)
    )
    if data is None:
        raise HTTPException(404, "No se encontró el archivo del ATS.")
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{document.file_name}"',
            "Cache-Control": "private, no-store",
        },
    )
