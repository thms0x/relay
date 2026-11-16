from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

AlertStatus = Literal["firing", "resolved"]


class AltertManagerAlert(BaseModel):
    status: AlertStatus
    fingerprint: str = Field(min_length=1, max_length=128)
    labels: dict[str, str]
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: AwareDatetime
    endsAt: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_occurrence(self):
        for name, limit in (("alertname", 255), ("service", 100), ("severity", 50)):
            if len(self.labels.get(name, "")) > limit:
                raise ValueError(f"labels.{name} must be at most {limit} characters")

        # Alertmanager uses the Go zero timestamp when the end is unknown.
        if self.endsAt == datetime.min.replace(tzinfo=timezone.utc):
            self.endsAt = None
        if self.status == "resolved" and self.endsAt is None:
            raise ValueError("resolved alerts require endsAt")
        if self.endsAt is not None and self.endsAt < self.startsAt:
            raise ValueError("endsAt must not precede startsAt")
        return self


class AlertManagerWebhook(BaseModel):
    status: AlertStatus
    alerts: list[AltertManagerAlert]


class Incident(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    alert_fingerprint: str
    title: str
    service: str
    severity: str
    summary: str
    status: str
    created_at: datetime
    alert_started_at: datetime | None = None
    alert_ended_at: datetime | None = None
    resolved_at: datetime | None = None
    first_received_at: datetime | None = None
    last_received_at: datetime | None = None
    alert_labels: dict[str, str] | None = None
    alert_annotations: dict[str, str] | None = None


class IncidentEvent(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    incident_id: UUID
    status: AlertStatus
    outcome: Literal["opened", "resolved", "duplicate", "stale"]
    alert_ended_at: datetime | None
    received_at: datetime
    alert_labels: dict[str, str]
    alert_annotations: dict[str, str]
