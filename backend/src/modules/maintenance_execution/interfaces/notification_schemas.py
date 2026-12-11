from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class NotificationActivity(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    activity_id: UUID
    version_id: UUID
    work_order: str = Field(default="", max_length=120)
    name: str = Field(max_length=280)
    location: str = Field(default="", max_length=2000)
    started_at: datetime | None = None
    ended_at: datetime | None = None
    responsible: str = Field(default="", max_length=2000)
    description: str = Field(default="", max_length=20000)
    final_status: str = Field(default="", max_length=120)

    @field_validator("work_order")
    @classmethod
    def safe_order(cls, value):
        if any(ord(c) < 32 for c in value):
            raise ValueError("La OT no puede contener saltos de línea ni caracteres de control.")
        return value


class NotificationPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date
    shift: Literal["DAY", "NIGHT"]
    kind: Literal["CONFORMITY", "SUMMARY"]
    activities: list[NotificationActivity] = Field(min_length=1, max_length=30)
    confirm_operational: bool = False
    confirm_sap_upload: bool = False


class NotificationDraft(BaseModel):
    recipient: str
    subject: str
    html: str
    text: str
    ready_to_send: bool
    warnings: list[str]
