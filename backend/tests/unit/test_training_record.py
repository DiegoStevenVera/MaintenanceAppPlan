import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.config import settings
from modules.maintenance_execution.application.training_record import (
    TrainingContent,
    apply_changes,
    default_trainer_role,
    generate,
    ready,
    render_training,
    require_training_for_start,
)
from modules.maintenance_execution.infrastructure.postgres.report_writer import (
    ReportValidationError,
)
from modules.maintenance_execution.interfaces.training_record_router import require_owner


@pytest.mark.parametrize(
    "job_title,expected",
    [
        (
            " Ingeniero de Mantenimiento de Sistemas de Señalización ",
            "Ingeniero de Mantenimiento de Sistemas de Señalización",
        ),
        ("Administrador", ""),
        ("MAINTENANCE_ENGINEER", ""),
        ("Coordinador de mantenimiento", "Coordinador de mantenimiento"),
        (None, ""),
    ],
)
def test_training_defaults_to_actual_job_title(job_title, expected):
    assert default_trainer_role(job_title) == expected


def sample():
    attendees = [
        {
            "id": str(uuid4()),
            "name": "Asistente",
            "identity": "12345678",
            "company": "Hitachi Rail STS",
        }
    ]
    content = TrainingContent(
        topic="Charla de inicio", date="2026-12-10", trainer_role="Ingeniería", attendees=attendees
    ).model_dump(mode="json")
    stroke = [[{"x": 0, "y": 0}, {"x": 12, "y": 8}]]
    record = SimpleNamespace(
        content=content,
        signatures={"trainer": stroke, attendees[0]["id"]: stroke},
        trainer_id="trainer-1",
        trainer_name="Capacitador de prueba",
        generated_at=None,
        revision=1,
    )
    activity = SimpleNamespace(
        id=uuid4(),
        internal_code="PREV-1",
        activity_type="PREVENTIVE",
        status="SCHEDULED",
        actual_start_at=None,
    )
    return activity, record


def test_preventive_cannot_start_before_training_pdf(monkeypatch):
    monkeypatch.setattr(settings, "preventive_training_required", True)
    activity, record = sample()
    session = SimpleNamespace(get=AsyncMock(return_value=None))
    for value in (None, record):
        session.get.return_value = value
        with pytest.raises(ReportValidationError, match="Registro de Entrenamiento"):
            asyncio.run(require_training_for_start(session, activity))
    record.generated_at = datetime.now(timezone.utc)
    assert asyncio.run(require_training_for_start(session, activity)) == record.generated_at
    activity.activity_type = "CORRECTIVE"
    session.get.reset_mock()
    asyncio.run(require_training_for_start(session, activity))
    session.get.assert_not_awaited()


def test_saving_next_attendee_preserves_other_signatures():
    _, record = sample()
    original = record.content["attendees"][0]
    extra = {**original, "id": str(uuid4()), "identity": "87654321"}
    apply_changes(record, {**record.content, "attendees": [original, extra]})
    assert set(record.signatures) == {"trainer", original["id"]}
    assert not ready(record)
    apply_changes(record, {**record.content, "attendees": [{**original, "company": "Otra"}, extra]})
    assert set(record.signatures) == {"trainer"}
    apply_changes(record, {**record.content, "topic": "Otro tema"})
    assert not record.signatures


def test_only_trainer_edits_current_draft():
    activity, record = sample()
    for actor, revision, status in (("other", 1, 403), ("trainer-1", 2, 409)):
        with pytest.raises(HTTPException) as exc:
            require_owner(activity, record, SimpleNamespace(id=actor), revision)
        assert exc.value.status_code == status


def test_pdf_reuses_trainer_signature_and_stays_immutable():
    weasyprint = pytest.importorskip("weasyprint")
    activity, record = sample()
    attendee = record.content["attendees"][0]["id"]
    stroke = record.signatures.pop(attendee)
    with pytest.raises(ReportValidationError, match="todas las firmas"):
        asyncio.run(generate(record, activity))
    record.signatures[attendee] = [[{"x": 0, "y": 30}, {"x": 22, "y": 0}]]
    html = render_training(record)
    assert 'src="data:image/png;base64,' in html
    assert html.count('d="M 5.00 4.00') == 2
    assert html.count("Capacitador de prueba") == 2
    assert "00:10" in html and "Responsable del Registro (19)" in html
    assert len(weasyprint.HTML(string=html).render().pages) == 1
    first = asyncio.run(generate(record, activity))
    original = record.pdf
    second = asyncio.run(generate(record, activity))
    assert first == second and record.pdf is original and original.startswith(b"%PDF")
