from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from sentinelops.alerts.schemas import Alert

RunStatus = Literal["queued", "running", "completed", "failed"]


class CreateInvestigation(BaseModel):
    alert_ids: list[UUID] = Field(min_length=1)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    window_start: AwareDatetime
    window_end: AwareDatetime

    @model_validator(mode="after")
    def validate_window(self):
        if (
            not timedelta(0)
            < self.window_end - self.window_start
            <= timedelta(hours=24)
        ):
            raise ValueError("Observation window must be positive and at most 24 hours")
        self.alert_ids = sorted(set(self.alert_ids))
        self.window_start = self.window_start.astimezone(timezone.utc)
        self.window_end = self.window_end.astimezone(timezone.utc)
        return self


class RunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    investigation_id: UUID
    number: int
    status: RunStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    heartbeat_at: datetime | None
    model: str | None
    error: dict | None


class RunDetail(RunSummary):
    input_snapshot: dict
    analysis: str | None
    usage: dict | None


class Investigation(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    window_start: datetime
    window_end: datetime
    created_at: datetime
    updated_at: datetime
    latest_run: RunSummary | None = None


class InvestigationDetail(Investigation):
    alerts: list[Alert]


class Evidence(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    run_id: UUID
    sequence: int
    source: str
    name: str
    arguments: dict
    result: dict | list | str | None
    error: dict | None
    started_at: datetime
    finished_at: datetime | None
