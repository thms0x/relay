from datetime import datetime, timezone
from uuid import UUID, uuid4

from sentinelops.incidents.repository import IncidentRepository
from sentinelops.incidents.schemas import AltertManagerAlert, Incident, IncidentEvent
from sentinelops.models import IncidentEventRecord, IncidentRecord


class IncidentService:
    def __init__(self, repository: IncidentRepository):
        self.repository = repository

    async def process_alert(
        self, alert: AltertManagerAlert, received_at: datetime | None = None
    ) -> tuple[Incident, bool]:
        received_at = received_at or datetime.now(timezone.utc)
        resolved = alert.status == "resolved"
        record = IncidentRecord(
            id=uuid4(),
            alert_fingerprint=alert.fingerprint,
            title=alert.labels.get("alertname", "No title"),
            service=alert.labels.get("service", "Unknown service"),
            severity=alert.labels.get("severity", "Unknown severity"),
            summary=alert.annotations.get("summary", "No summary"),
            status="resolved" if resolved else "open",
            created_at=received_at,
            alert_started_at=alert.startsAt,
            alert_ended_at=alert.endsAt,
            resolved_at=received_at if resolved else None,
            first_received_at=received_at,
            last_received_at=received_at,
            alert_labels=alert.labels,
            alert_annotations=alert.annotations,
        )
        saved = await self.repository.insert_if_absent(record)
        inserted = saved is not None
        if saved is None:
            # INSERT arbitrates concurrent first deliveries; the row lock serializes
            # later transitions until the surrounding webhook transaction commits.
            saved = await self.repository.get_occurrence_for_update(
                alert.fingerprint, alert.startsAt
            )

        if inserted:
            outcome = "resolved" if resolved else "opened"
        elif saved.status == "resolved":
            outcome = (
                "duplicate"
                if resolved and saved.alert_ended_at == alert.endsAt
                else "stale"
            )
        elif resolved:
            saved.status = "resolved"
            saved.alert_ended_at = alert.endsAt
            saved.resolved_at = received_at
            outcome = "resolved"
        else:
            outcome = "duplicate"

        saved.first_received_at = min(saved.first_received_at, received_at)
        saved.last_received_at = max(saved.last_received_at, received_at)
        await self.repository.add_event(
            IncidentEventRecord(
                incident_id=saved.id,
                status=alert.status,
                outcome=outcome,
                alert_ended_at=alert.endsAt,
                received_at=received_at,
                alert_labels=alert.labels,
                alert_annotations=alert.annotations,
            )
        )
        return Incident.model_validate(saved), inserted and not resolved

    async def get_incident(self, incident_id: UUID) -> Incident | None:
        record = await self.repository.get_by_id(incident_id)
        return Incident.model_validate(record) if record is not None else None

    async def list_incidents(self) -> list[Incident]:
        records = await self.repository.list_incidents()
        return [Incident.model_validate(record) for record in records]

    async def list_events(self, incident_id: UUID) -> list[IncidentEvent]:
        records = await self.repository.list_events(incident_id)
        return [IncidentEvent.model_validate(record) for record in records]
