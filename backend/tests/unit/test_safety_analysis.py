import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.config import settings
from modules.maintenance_execution.application import document_package as package_module
from modules.maintenance_execution.application.safety_analysis import (
    ATSContent,
    SafetyAnalysisService,
    SaveATSRequest,
    require_generated_for_start,
    render_ats,
)
from modules.maintenance_execution.infrastructure.postgres.report_models import (
    MaintenanceActivityRecord,
    MaintenanceATSRecord,
    MaintenanceTrainingRecord,
)
from modules.maintenance_execution.infrastructure.postgres.report_writer import (
    ReportValidationError,
)


def signed_ats():
    content = ATSContent(
        task="Preventivo de prueba",
        location="Taller",
        rows=[
            {
                "task": "Inspección",
                "hazard": "Ejemplo",
                "risk": "Ejemplo",
                "consequence": "Ejemplo",
                "control": "Ejemplo",
            }
        ],
        participants=["worker"],
        reviewed=True,
    )
    signature = {
        "name": "Operador",
        "role": "Ingeniería",
        "time": "2026-12-10T14:10:00+00:00",
        "strokes": [[{"x": 0, "y": 0}, {"x": 10, "y": 10}]],
    }
    return SimpleNamespace(
        content=content.model_dump(),
        signatures={
            "participants": {"worker": {**signature, "id": "worker"}},
            "supervisor": {**signature, "id": "supervisor"},
        },
        started_at=None,
        frozen_html=None,
        is_sample=False,
        generated_at=None,
        revision=1,
    )


def test_preventive_start_requires_generated_ats_and_matching_supervisor(monkeypatch):
    monkeypatch.setattr(settings, "preventive_ats_required", True)
    activity = SimpleNamespace(id=uuid4(), activity_type="PREVENTIVE")
    session = SimpleNamespace(get=AsyncMock(return_value=None))
    clock = datetime.now(timezone.utc) - timedelta(days=1)
    with pytest.raises(ReportValidationError, match="firma y genera"):
        asyncio.run(require_generated_for_start(session, activity, "supervisor", clock))
    ats = signed_ats()
    session.get.return_value = ats
    with pytest.raises(ReportValidationError, match="firma y genera"):
        asyncio.run(require_generated_for_start(session, activity, "supervisor", clock))
    ats.started_at = ats.generated_at = clock
    with pytest.raises(ReportValidationError, match="Debe iniciar"):
        asyncio.run(require_generated_for_start(session, activity, "worker", clock))
    start = asyncio.run(require_generated_for_start(session, activity, "supervisor", clock))
    assert ats.started_at == clock and start > clock


def test_generate_requires_review_and_all_signatures():
    activity = SimpleNamespace(status="SCHEDULED", actual_start_at=None)
    service = SafetyAnalysisService(None)
    ats = signed_ats()
    ats.content["reviewed"] = False
    with pytest.raises(ReportValidationError, match="Completa y revisa"):
        asyncio.run(service.generate(activity, ats, allow_draft=True))
    ats.content["reviewed"] = True
    supervisor = ats.signatures.pop("supervisor")
    with pytest.raises(ReportValidationError, match="Falta la firma del supervisor"):
        asyncio.run(service.generate(activity, ats, allow_draft=True))
    ats.signatures["supervisor"] = supervisor
    ats.signatures["participants"] = {}
    with pytest.raises(ReportValidationError, match="Faltan firmas"):
        asyncio.run(service.generate(activity, ats, allow_draft=True))
    assert ats.started_at is None and ats.generated_at is None


def test_corrective_start_and_historical_preventive_do_not_create_ats(monkeypatch):
    monkeypatch.setattr(settings, "preventive_ats_required", True)
    now = datetime.now(timezone.utc)
    activity = SimpleNamespace(id=uuid4(), activity_type="CORRECTIVE")
    session = SimpleNamespace(get=AsyncMock())
    assert asyncio.run(require_generated_for_start(session, activity, "user", now)) == now
    session.get.assert_not_awaited()
    activity.status, activity.actual_start_at = "CLOSED", now
    with pytest.raises(ReportValidationError, match="antes de iniciar"):
        SafetyAnalysisService.ensure_editable(activity)


def test_edits_clear_signatures_and_frozen_ats_cannot_be_edited():
    ats = signed_ats()
    activity = SimpleNamespace(id=uuid4(), status="SCHEDULED", actual_start_at=None)
    service = SafetyAnalysisService(None)
    service.candidates = AsyncMock(return_value=[SimpleNamespace(id="worker")])
    updated = ATSContent.model_validate({**ats.content, "location": "Otro lugar"})
    asyncio.run(service.save(activity, ats, SaveATSRequest(revision=1, content=updated)))
    assert ats.signatures == {} and ats.revision == 2
    ats.started_at = datetime.now(timezone.utc)
    with pytest.raises(ReportValidationError, match="antes de iniciar"):
        asyncio.run(service.save(activity, ats, SaveATSRequest(revision=2, content=updated)))


@pytest.mark.parametrize("is_sample", [False, True])
def test_signed_pdf_is_generated_once_and_remains_the_same_after_close(monkeypatch, is_sample):
    pytest.importorskip("weasyprint")
    monkeypatch.setattr(settings, "environment", "dev")
    activity = SimpleNamespace(
        id=uuid4(),
        internal_code="PREV-1",
        activity_type="PREVENTIVE",
        status="SCHEDULED",
        actual_start_at=None,
    )
    ats = signed_ats()
    ats.is_sample = is_sample
    session = SimpleNamespace(get=AsyncMock(return_value=ats), flush=AsyncMock())
    service = SafetyAnalysisService(session)

    async def run():
        clicked_at = datetime.now(timezone.utc)
        before = await service.generate(activity, ats, allow_draft=True)
        assert activity.status == "SCHEDULED" and activity.actual_start_at is None
        assert ats.started_at == ats.generated_at and ats.started_at >= clicked_at
        assert "validez de 8 horas" in ats.frozen_html
        assert "NO AUTORIZA TRABAJO REAL" not in ats.frozen_html
        assert "Código: ML2-AST-SSO-0069.1-FR" in ats.frozen_html
        assert "Versión: 06" in ats.frozen_html
        assert "Fecha de aprob.: 12/02/2024" in ats.frozen_html
        assert "SUPERV./ING. A CARGO</td><td>Operador</td>" in ats.frozen_html
        for label in ("JEFE DE GRUPO", "SSOMA"):
            assert f"<td>{label}</td><td></td><td></td><td></td>" in ats.frozen_html
        assert "09:10</td>" in ats.frozen_html
        assert "09:10:00" not in ats.frozen_html
        pdf = ats.pdf
        activity.status = "CLOSED"
        after = await service.generate(activity, ats)
        assert before == after and ats.pdf == pdf and pdf.startswith(b"%PDF")
        session.flush.assert_awaited_once()

    asyncio.run(run())


def test_ats_uses_four_printed_hazard_slots_and_preserves_legacy_drafts():
    from pydantic import ValidationError

    ats = signed_ats()
    legacy = {
        "task": "Tarea anterior",
        "hazard": "Peligro anterior",
        "risk": "Riesgo",
        "consequence": "Consecuencia",
        "control": "Control",
    }
    current = ATSContent.model_validate({**ats.content, "rows": [legacy]}).model_dump()
    assert current["rows"][0]["hazards"][0]["hazard"] == "Peligro anterior"
    assert "Peligro anterior" in render_ats(
        {**ats.content, "rows": [legacy]}, ats.signatures, datetime.now(timezone.utc)
    )

    hazard = current["rows"][0]["hazards"][0]
    current["rows"][0]["hazards"] = [hazard, {**hazard, "hazard": "Segundo peligro"}]
    html = render_ats(current, ats.signatures, datetime.now(timezone.utc))
    assert html.count('<tbody class="task-block">') == 7
    assert html.count('rowspan="4"') == 14
    first_block = html.split('<tbody class="task-block">')[1].split("</tbody>")[0]
    assert first_block.count("<tr>") == 4
    assert "Peligro anterior" in first_block and "Segundo peligro" in first_block
    assert first_block.count("Tarea anterior") == 1
    current["rows"][0]["hazards"] = [hazard] * 5
    with pytest.raises(ValidationError):
        ATSContent.model_validate(current)


@pytest.mark.parametrize(
    "tasks,signers,expected_pages", [(1, 1, 2), (7, 5, 2), (8, 5, 3), (7, 12, 2)]
)
def test_revision_06_pdf_preserves_task_and_signature_slots(tasks, signers, expected_pages):
    weasyprint = pytest.importorskip("weasyprint")
    ats = signed_ats()
    ats.content["rows"] = [
        {**ats.content["rows"][0], "task": f"Tarea {i}"} for i in range(1, tasks + 1)
    ]
    signer = ats.signatures["participants"]["worker"]
    ats.content["participants"] = [f"worker-{i}" for i in range(signers)]
    ats.signatures["participants"] = {
        key: {**signer, "name": f"Operador {i}"}
        for i, key in enumerate(ats.content["participants"])
    }

    html = render_ats(ats.content, ats.signatures, datetime.now(timezone.utc))
    pages = html.split('<section class="')[1:]
    assert [page.count('class="task-block"') for page in pages] == [3] + [4] * (expected_pages - 1)
    assert f'<td class="sequence" rowspan="4">Tarea {tasks}</td>' in pages[tasks // 4]
    assert all('class="people"' not in page for page in pages[:-1])
    people = pages[-1].split('<table class="people">')[1].split("</table>")[0]
    assert people.count("<tbody>") == max(5, signers)
    assert people.count('class="sig"') == signers
    assert len(weasyprint.HTML(string=html).render().pages) == expected_pages


def test_previously_frozen_ats_keeps_its_original_timestamp_when_exported():
    pytest.importorskip("weasyprint")
    ats = signed_ats()
    original = datetime.now(timezone.utc) - timedelta(days=1)
    ats.started_at = original
    ats.frozen_html = "<html><body>ATS firmado anteriormente</body></html>"
    activity = SimpleNamespace(id=uuid4(), internal_code="PREV-1", status="CLOSED")
    service = SafetyAnalysisService(SimpleNamespace(flush=AsyncMock()))
    asyncio.run(service.generate(activity, ats))
    assert ats.started_at == original and ats.pdf.startswith(b"%PDF")


@pytest.mark.parametrize("calibration", [False, True])
@pytest.mark.parametrize("training", [False, True])
def test_folio_includes_ats_and_only_applicable_report_kinds(calibration, training):
    activity = SimpleNamespace(id=uuid4(), activity_type="PREVENTIVE", internal_code="PREV-1")
    ats = signed_ats()
    ats.started_at = ats.generated_at = datetime.now(timezone.utc)

    async def get(model, _id):
        return {
            MaintenanceActivityRecord: activity,
            MaintenanceATSRecord: ats,
            MaintenanceTrainingRecord: SimpleNamespace(generated_at=ats.generated_at)
            if training
            else None,
        }[model]

    service = package_module.ReportDocumentPackageService(SimpleNamespace(get=get))
    kinds = ["PREVENTIVE", "CALIBRATION"] if calibration else ["PREVENTIVE"]
    service._latest_versions = AsyncMock(
        return_value=[
            (kind, SimpleNamespace(id=uuid4(), document_status="FINALIZED")) for kind in kinds
        ]
    )
    service._writer.get_version_detail = AsyncMock(
        return_value=SimpleNamespace(generated_report=None)
    )
    result = asyncio.run(service.get(str(activity.id)))
    expected = [*kinds, "SAFETY_ANALYSIS"] + (["TRAINING_RECORD"] if training else [])
    assert [doc.report_kind for doc in result.documents] == expected
    assert result.documents[len(kinds)].generated_report.download_path.endswith(
        "/safety-analysis/pdf"
    )
    if training:
        assert result.documents[-1].generated_report.download_path.endswith("/training-record/pdf")
