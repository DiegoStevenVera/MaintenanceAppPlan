"""Fixed daily notification templates. Only activity data and date/shift vary."""

import html
import re
import unicodedata
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from modules.maintenance_execution.interfaces.notification_schemas import (
    NotificationDraft,
    NotificationPreviewRequest,
)

LIMA = ZoneInfo("America/Lima")
HEADERS = (
    "Orden de trabajo SAP",
    "Nombre de la actividad",
    "Ubicación",
    "Hora de Inicio",
    "Hora de Fin",
    "Responsable del Servicio",
    "Descripción de la actividad",
    "Estatus final del sistema",
)


def shift_window(day, shift):
    start = datetime.combine(day, time(8 if shift == "DAY" else 20), LIMA)
    return start, start + timedelta(hours=12)


def order_subject(orders):
    matches = [re.fullmatch(r"(.+-)(\d+)", order) for order in orders]
    if len(orders) > 1 and all(matches) and len({m[1] for m in matches}) == 1:
        return matches[0][1] + "(" + "/".join(m[2] for m in matches) + ")"
    return " / ".join(orders)


def operative(value):
    normalized = "".join(
        c for c in unicodedata.normalize("NFD", value.casefold()) if unicodedata.category(c) != "Mn"
    )
    return normalized.strip() in {
        "operativo",
        "operativa",
        "operativo total",
        "conforme",
        "satisfactorio",
        "equipo operativo",
    }


def render_notification(request: NotificationPreviewRequest, recipient: str) -> NotificationDraft:
    rows = request.activities
    if len({row.activity_id for row in rows}) != len(rows):
        raise ValueError("No se puede incluir dos veces la misma actividad.")
    for row in rows:
        if not all(
            (
                row.work_order,
                row.name,
                row.location,
                row.responsible,
                row.description,
                row.final_status,
            )
        ):
            raise ValueError(
                f"Completa la OT y todos los detalles de {row.name or 'la actividad'}."
            )
        if row.started_at is None or row.ended_at is None:
            raise ValueError(f"Completa las horas de inicio y fin de {row.name}.")
        if row.started_at.utcoffset() is None or row.ended_at.utcoffset() is None:
            raise ValueError("Las horas deben incluir su zona horaria.")
        if row.ended_at <= row.started_at:
            raise ValueError(f"La hora de fin de {row.name} debe ser posterior a la de inicio.")
        start, end = shift_window(request.day, request.shift)
        if not start < row.ended_at <= end:
            raise ValueError(f"La hora de fin de {row.name} debe pertenecer al turno seleccionado.")
    day = request.day.strftime("%d/%m/%Y")
    warnings = []
    if request.kind == "CONFORMITY":
        orders = list(dict.fromkeys(row.work_order for row in rows))
        subject = f"{day} - OT {order_subject(orders)} - Conformidad de Actividad de Mantenimiento Señalización"
        listing = "\n\n".join(f"{row.work_order} - {row.name}" for row in rows)
        body = (
            "Estimada Sala OYM de la Concesionaria:\n\n"
            "A través de la presente confirmamos que, para la intervención relacionada con las OT:\n\n"
            + listing
            + "\n\nHITACHI mantenimiento ha concluido sus actividades de mantenimiento preventivo. "
            "En ese sentido, confirmamos que el equipamiento / sistema relacionado a esta actividad "
            "se encuentra en condiciones de ser operado.\n\n"
            "Se anota por parte de HITACHI Mantenimiento, al término de sus actividades motivo de esta comunicación, "
            "los siguientes comentarios complementarios: NINGUNO.\n\nSaludos Cordiales."
        )
        content = "".join(
            "<p>" + html.escape(paragraph).replace("\n", "<br>") + "</p>"
            for paragraph in body.split("\n\n")
        )
        if not request.confirm_operational:
            warnings.append(
                "Confirma que los equipos pueden operarse y que no hay comentarios complementarios."
            )
        if not all(operative(row.final_status) for row in rows):
            warnings.append(
                "La conformidad requiere estado operativo en todas las actividades seleccionadas."
            )
    else:
        subject = f"Actividades de Mantenimiento Señalización - Turno {'Día' if request.shift == 'DAY' else 'Noche'} {day}"
        table_rows = []
        plain_rows = []
        for row in rows:
            started, ended = row.started_at.astimezone(LIMA), row.ended_at.astimezone(LIMA)
            # Keep the date visible when a night shift crosses midnight.
            fmt = "%H:%M" if started.date() == ended.date() else "%d/%m %H:%M"
            values = (
                row.work_order,
                row.name,
                row.location,
                started.strftime(fmt),
                ended.strftime(fmt),
                row.responsible,
                row.description,
                row.final_status,
            )
            table_rows.append(
                "<tr>"
                + "".join(
                    '<td style="border:1px solid #111;padding:8px;vertical-align:top;color:#111;background:#fff">'
                    + html.escape(value).replace("\n", "<br>")
                    + "</td>"
                    for value in values
                )
                + "</tr>"
            )
            plain_rows.append(
                "\n".join(f"{key}: {value}" for key, value in zip(HEADERS, values, strict=True))
            )
        footer = "Cabe mencionar que ya se encuentran cargados en cada OT del SAP los archivos correspondientes a cada actividad de mantenimiento."
        body = (
            "Buenos tardes,\n\nSe comunican las actividades de mantenimiento realizados:\n\n"
            + "\n\n".join(plain_rows)
            + "\n\n"
            + footer
            + "\n\nSaludos cordiales."
        )
        content = (
            "<p>Buenos tardes,</p><p>Se comunican las actividades de mantenimiento realizados:</p>"
            '<table style="border-collapse:collapse;width:100%;font-size:12px"><thead><tr>'
            + "".join(
                '<th style="border:1px solid #111;padding:8px;text-align:left;background:#0874c9;color:#fff">'
                + html.escape(header)
                + "</th>"
                for header in HEADERS
            )
            + "</tr></thead><tbody>"
            + "".join(table_rows)
            + "</tbody></table><p>"
            + html.escape(footer)
            + "</p><p>Saludos cordiales.</p>"
        )
        if not request.confirm_sap_upload:
            warnings.append(
                "Confirma que los archivos correspondientes ya están cargados en las OT de SAP."
            )
    if len(subject) > 950:
        raise ValueError("El asunto contiene demasiadas OT. Reduce la selección de actividades.")
    document = (
        '<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body style="font-family:Arial,sans-serif;color:#111;background:#fff">'
        + content
        + "</body></html>"
    )
    return NotificationDraft(
        recipient=recipient,
        subject=subject,
        html=document,
        text=body,
        ready_to_send=not warnings,
        warnings=warnings,
    )
