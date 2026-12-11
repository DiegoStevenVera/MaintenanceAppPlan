"""Notification preparation against a disposable database; never sends email."""

import asyncio
import os
from datetime import date, datetime
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.skipif(
    os.getenv("TEST_NOTIFICATIONS_DB") != "1", reason="Requires disposable PostgreSQL"
)


def test_notification_sources_recipient_permissions_and_stale_reports():
    asyncio.run(workflow())


async def workflow():
    import app.models  # noqa: F401
    from app.database import async_session_factory, engine
    from app.main import create_app
    from modules.identity_access.application.security import create_access_token
    from modules.identity_access.infrastructure.postgres.models import (
        RoleModulePermissionRecord,
        UserRecord,
    )
    from modules.identity_access.interfaces.schemas import UserDTO
    from modules.maintenance_execution.application.activity_notifications import LIMA
    from modules.maintenance_execution.infrastructure.postgres.report_models import (
        MaintenanceActivityRecord,
        MaintenanceReportRecord,
        PreventiveReportDetailRecord,
        ReportParticipantRecord,
        ReportVersionRecord,
    )
    from modules.organizational_context.infrastructure.postgres.models import (
        ProjectRecord,
        SiteRecord,
        StageRecord,
        SubsystemRecord,
        SystemRecord,
    )
    from shared_kernel.schemas import UserRole

    suffix = uuid4().hex
    user = UserDTO(
        id=suffix,
        name="Ingeniero",
        email=f"{suffix}@test.local",
        role=UserRole.MAINTENANCE_ENGINEER,
        role_label="Ingeniero",
    )
    try:
        async with async_session_factory() as session:
            await session.merge(
                RoleModulePermissionRecord(
                    role=user.role.value, module="PREVENTIVE", permission_level="WRITE"
                )
            )
            session.add(
                UserRecord(
                    id=user.id,
                    name=user.name,
                    email=user.email,
                    role=user.role.value,
                    role_label=user.role_label,
                    password_hash="disabled",
                )
            )
            site = SiteRecord(id=uuid4(), name=suffix)
            session.add(site)
            await session.flush()
            project = ProjectRecord(id=uuid4(), name=suffix, site_id=site.id)
            session.add(project)
            await session.flush()
            stage = StageRecord(id=uuid4(), name=suffix, project_id=project.id)
            system = SystemRecord(id=uuid4(), name=suffix, project_id=project.id)
            session.add_all([stage, system])
            await session.flush()
            sub = SubsystemRecord(id=uuid4(), name=suffix, code=suffix, system_id=system.id)
            session.add(sub)
            await session.flush()
            start = datetime(2026, 9, 11, 9, tzinfo=LIMA)
            end = datetime(2026, 9, 11, 20, tzinfo=LIMA)
            activity = MaintenanceActivityRecord(
                id=uuid4(),
                activity_type="PREVENTIVE",
                status="COMPLETED",
                project_id=project.id,
                subsystem_id=sub.id,
                title="Cambavía",
                internal_code=suffix,
                work_order="SPV-SEM37-2026-191",
                actual_start_at=start,
                actual_end_at=end,
            )
            session.add(activity)
            await session.flush()
            report = MaintenanceReportRecord(
                id=uuid4(),
                maintenance_activity_id=activity.id,
                report_kind="PREVENTIVE",
                report_number=1,
                status="FINALIZED",
                created_by_user_id=user.id,
            )
            calibration = MaintenanceReportRecord(
                id=uuid4(),
                maintenance_activity_id=activity.id,
                report_kind="CALIBRATION",
                report_number=99,
                status="FINALIZED",
                created_by_user_id=user.id,
            )
            session.add_all([report, calibration])
            await session.flush()
            version = ReportVersionRecord(
                id=uuid4(),
                maintenance_report_id=report.id,
                version_number=1,
                document_status="FINALIZED",
                created_by_user_id=user.id,
                summary="Inspección visual",
            )
            draft = ReportVersionRecord(
                id=uuid4(),
                maintenance_report_id=report.id,
                version_number=2,
                document_status="DRAFT",
                created_by_user_id=user.id,
                summary="NO INCLUIR BORRADOR",
            )
            calibration_version = ReportVersionRecord(
                id=uuid4(),
                maintenance_report_id=calibration.id,
                version_number=1,
                document_status="FINALIZED",
                created_by_user_id=user.id,
                summary="NO DUPLICAR CALIBRACIÓN",
            )
            session.add_all([version, draft, calibration_version])
            await session.flush()
            session.add(
                PreventiveReportDetailRecord(
                    report_version_id=version.id,
                    site_id=site.id,
                    project_id=project.id,
                    stage_id=stage.id,
                    system_id=system.id,
                    subsystem_id=sub.id,
                    location_path_snapshot="Patio",
                    actual_date=date(2026, 9, 11),
                    activity_started_at=start,
                    activity_ended_at=end,
                    final_result="Operativo Total",
                )
            )
            session.add(
                ReportParticipantRecord(
                    id=uuid4(),
                    report_version_id=version.id,
                    user_id=user.id,
                    role_snapshot="Ingeniero",
                    selected=True,
                )
            )
            await session.commit()
            activity_id, version_id = activity.id, version.id
        token, _ = create_access_token(user)
        async with AsyncClient(
            transport=ASGITransport(app=create_app()),
            base_url="http://test",
            headers={"Authorization": f"Bearer {token}"},
        ) as client:
            params = {"day": "2026-09-11", "shift": "DAY"}
            result = await client.get("/api/v1/activity-notifications/activities", params=params)
            assert result.status_code == 200, result.text
            rows = result.json()
            assert len(rows) == 1 and rows[0]["version_id"] == str(version_id)
            assert (
                rows[0]["responsible"] == "Ingeniero"
                and rows[0]["description"] == "Inspección visual"
            )
            assert rows[0]["final_status"] == "Operativo Total"
            assert (
                await client.get(
                    "/api/v1/activity-notifications/activities", params={**params, "shift": "NIGHT"}
                )
            ).json() == []
            payload = {**params, "kind": "SUMMARY", "activities": rows, "confirm_sap_upload": True}
            preview = await client.post("/api/v1/activity-notifications/preview", json=payload)
            assert preview.status_code == 200, preview.text
            assert preview.json()["recipient"] == user.email and preview.json()["ready_to_send"]
            assert preview.json()["html"].count("<td style=") == 8
            assert (
                await client.post(
                    "/api/v1/activity-notifications/preview",
                    json={**payload, "recipient": "other@test.local"},
                )
            ).status_code == 422
            async with async_session_factory() as session:
                source = await session.get(ReportVersionRecord, version_id)
                assert source.summary == "Inspección visual"
                reopened = await session.get(MaintenanceActivityRecord, activity_id)
                reopened.status = "IN_PROGRESS"
                await session.commit()
            assert (
                await client.post("/api/v1/activity-notifications/preview", json=payload)
            ).status_code == 409
            async with async_session_factory() as session:
                permission = await session.get(
                    RoleModulePermissionRecord, (user.role.value, "PREVENTIVE")
                )
                permission.permission_level = "READ"
                await session.commit()
            assert (
                await client.post("/api/v1/activity-notifications/preview", json=payload)
            ).status_code == 403
            assert (
                await client.get(
                    "/api/v1/activity-notifications/activities",
                    params=params,
                    headers={"Authorization": ""},
                )
            ).status_code == 401
    finally:
        await engine.dispose()
