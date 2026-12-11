from datetime import date, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from modules.maintenance_execution.application.activity_notifications import (
    LIMA,
    order_subject,
    render_notification,
    shift_window,
)
from modules.maintenance_execution.interfaces.notification_schemas import (
    NotificationActivity,
    NotificationPreviewRequest,
)


def activity(**changes):
    return NotificationActivity(
        **{
            "activity_id": uuid4(),
            "version_id": uuid4(),
            "work_order": "SPV-SEM37-2026-191",
            "name": "DESCARGA DE DATOS DEL CC EN TRENES",
            "location": "EEVI – EMSA",
            "started_at": datetime(2026, 9, 11, 11, 30, tzinfo=LIMA),
            "ended_at": datetime(2026, 9, 11, 13, tzinfo=LIMA),
            "responsible": "CARLOS / DIEGO",
            "description": "DESCARGA DE LOGS",
            "final_status": "Operativo Total",
            **changes,
        }
    )


def request(**changes):
    return NotificationPreviewRequest(
        **{
            "day": date(2026, 9, 11),
            "shift": "DAY",
            "kind": "CONFORMITY",
            "activities": [activity()],
            **changes,
        }
    )


def test_fixed_conformity_template_and_order_grouping():
    rows = [activity(work_order=f"SPV-SEM37-2026-{n}") for n in (191, 190, 189)]
    draft = render_notification(
        request(activities=rows, confirm_operational=True), "user@test.local"
    )
    assert (
        draft.subject
        == "11/09/2026 - OT SPV-SEM37-2026-(191/190/189) - Conformidad de Actividad de Mantenimiento Señalización"
    )
    assert draft.ready_to_send and draft.recipient == "user@test.local"
    assert "comentarios complementarios: NINGUNO." in draft.text
    assert "Estimada Sala OYM de la Concesionaria:" in draft.text
    assert "SPV-SEM37-2026-189 - DESCARGA" in draft.text
    assert order_subject(["SAP-1", "OTHER-2"]) == "SAP-1 / OTHER-2"
    assert order_subject(["SAP-1"]) == "SAP-1"


def test_confirmation_does_not_override_inoperative_status():
    assert not render_notification(request(), "a@b.com").ready_to_send
    result = render_notification(
        request(confirm_operational=True, activities=[activity(final_status="Inoperativo")]),
        "a@b.com",
    )
    assert not result.ready_to_send and "operativo" in result.warnings[0]


def test_html_table_escapes_all_dynamic_values_and_requires_sap_confirmation():
    data = request(
        kind="SUMMARY", activities=[activity(description='<script>alert("x")</script> & prueba')]
    )
    result = render_notification(data, "a@b.com")
    assert not result.ready_to_send
    assert result.html.count("<th style=") == 8 and result.html.count("<td style=") == 8
    assert "<script>" not in result.html and "&lt;script&gt;" in result.html
    assert "Turno Día 11/09/2026" in result.subject
    data.confirm_sap_upload = True
    assert render_notification(data, "a@b.com").ready_to_send


def test_night_shift_cross_midnight_and_exact_boundary():
    row = activity(
        started_at=datetime(2026, 9, 11, 23, tzinfo=LIMA),
        ended_at=datetime(2026, 9, 12, 8, tzinfo=LIMA),
    )
    result = render_notification(
        request(kind="SUMMARY", shift="NIGHT", activities=[row], confirm_sap_upload=True), "a@b.com"
    )
    assert "11/09 23:00" in result.html and "12/09 08:00" in result.html
    assert result.ready_to_send
    start, end = shift_window(date(2026, 9, 11), "DAY")
    assert start.hour == 8 and end.hour == 20
    assert render_notification(
        request(activities=[activity(ended_at=end)], confirm_operational=True), "a@b.com"
    ).ready_to_send


@pytest.mark.parametrize(
    "changes",
    [
        {"work_order": ""},
        {"responsible": ""},
        {"started_at": None},
        {"started_at": datetime(2026, 9, 11, 13, tzinfo=LIMA)},
        {"ended_at": datetime(2026, 9, 11, 21, tzinfo=LIMA)},
        {"started_at": datetime(2026, 9, 11, 11)},
    ],
)
def test_missing_invalid_or_out_of_shift_data_rejected(changes):
    with pytest.raises(ValueError):
        render_notification(request(activities=[activity(**changes)]), "a@b.com")


def test_duplicate_rows_header_injection_and_recipient_override_rejected():
    row = activity()
    with pytest.raises(ValueError):
        render_notification(request(activities=[row, row]), "a@b.com")
    with pytest.raises(ValidationError):
        activity(work_order="OT\nBcc:other@example.com")
    with pytest.raises(ValidationError):
        request(recipient="other@example.com")
