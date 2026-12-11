from collections import defaultdict
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session, uses_postgres
from modules.identity_access.infrastructure.postgres.models import UserRecord
from modules.identity_access.interfaces.dependencies import get_current_user
from modules.identity_access.interfaces.schemas import UserDTO
from modules.maintenance_execution.application.activity_notifications import (
    render_notification,
    shift_window,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    MaintenanceActivityRecord,
    MaintenanceReportRecord,
    PreventiveReportDetailRecord,
    PreventiveStepResultRecord,
    ReportParticipantRecord,
    ReportVersionRecord,
)
from modules.maintenance_execution.interfaces.notification_schemas import (
    NotificationActivity,
    NotificationDraft,
    NotificationPreviewRequest,
)

router = APIRouter(
    prefix="/activity-notifications",
    tags=["activity-notifications"],
    dependencies=[Depends(get_current_user)],
)


async def candidate_rows(session, day, shift):
    start, end = shift_window(day, shift)
    records = (
        await session.execute(
            select(MaintenanceActivityRecord, ReportVersionRecord, PreventiveReportDetailRecord)
            .join(
                MaintenanceReportRecord,
                MaintenanceReportRecord.maintenance_activity_id == MaintenanceActivityRecord.id,
            )
            .join(
                ReportVersionRecord,
                ReportVersionRecord.maintenance_report_id == MaintenanceReportRecord.id,
            )
            .outerjoin(
                PreventiveReportDetailRecord,
                PreventiveReportDetailRecord.report_version_id == ReportVersionRecord.id,
            )
            .where(
                MaintenanceActivityRecord.activity_type == "PREVENTIVE",
                MaintenanceActivityRecord.status.in_(["COMPLETED", "CLOSED"]),
                MaintenanceReportRecord.report_kind == "PREVENTIVE",
                ReportVersionRecord.document_status == "FINALIZED",
            )
            .order_by(
                MaintenanceReportRecord.report_number.desc(),
                ReportVersionRecord.version_number.desc(),
                ReportVersionRecord.created_at.desc(),
            )
        )
    ).all()
    latest = {}
    for activity, version, detail in records:
        latest.setdefault(activity.id, (activity, version, detail))
    included = []
    for activity, version, detail in latest.values():
        finished = (
            (detail.activity_ended_at if detail else None)
            or activity.actual_end_at
            or activity.completed_at
        )
        if finished and start < finished <= end:
            included.append((activity, version, detail))
    ids = [version.id for _, version, _ in included]
    participants, descriptions = defaultdict(list), defaultdict(list)
    if ids:
        for version_id, name in (
            await session.execute(
                select(ReportParticipantRecord.report_version_id, UserRecord.name)
                .join(UserRecord, UserRecord.id == ReportParticipantRecord.user_id)
                .where(
                    ReportParticipantRecord.report_version_id.in_(ids),
                    ReportParticipantRecord.selected.is_(True),
                )
                .order_by(UserRecord.name)
            )
        ).all():
            participants[version_id].append(name)
        for step in (
            await session.scalars(
                select(PreventiveStepResultRecord)
                .where(
                    PreventiveStepResultRecord.report_version_id.in_(ids),
                    PreventiveStepResultRecord.is_completed.is_(True),
                )
                .order_by(PreventiveStepResultRecord.sequence_snapshot)
            )
        ).all():
            descriptions[step.report_version_id].append(
                " - ".join(filter(None, (step.title_snapshot, step.comment)))
            )
    return [
        NotificationActivity(
            activity_id=activity.id,
            version_id=version.id,
            work_order=activity.work_order or activity.sap_order or "",
            name=activity.title,
            location=(detail.location_path_snapshot if detail else None)
            or activity.location_path_snapshot
            or "",
            started_at=(detail.activity_started_at if detail else None) or activity.actual_start_at,
            ended_at=(detail.activity_ended_at if detail else None)
            or activity.actual_end_at
            or activity.completed_at,
            responsible=" / ".join(participants[version.id]),
            description="\n".join(descriptions[version.id]) or version.summary or "",
            final_status=(detail.final_result or "") if detail else "",
        )
        for activity, version, detail in included
    ]


@router.get("/activities", response_model=list[NotificationActivity])
async def notification_activities(
    day: date, shift: Literal["DAY", "NIGHT"], session: AsyncSession = Depends(get_session)
):
    return await candidate_rows(session, day, shift) if uses_postgres() else []


@router.post("/preview", response_model=NotificationDraft)
async def notification_preview(
    payload: NotificationPreviewRequest,
    user: UserDTO = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if not uses_postgres():
        raise HTTPException(
            status_code=501, detail="La notificación requiere actividades de PostgreSQL."
        )
    current = {
        row.activity_id: row for row in await candidate_rows(session, payload.day, payload.shift)
    }
    for row in payload.activities:
        source = current.get(row.activity_id)
        if source is None or source.version_id != row.version_id:
            raise HTTPException(
                status_code=409,
                detail="Una actividad o su reporte cambió. Recarga antes de preparar el correo.",
            )
    try:
        return render_notification(payload, user.email)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
