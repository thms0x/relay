from datetime import datetime, timezone
from uuid import UUID, uuid4

from sentinelops.incidents.schemas import AltertManagerAlert, Incident
from sentinelops.incidents.repository import IncidentRepository
from sentinelops.models import IncidentRecord

class IncidentService:
    def __init__(self, repository: IncidentRepository):
        self.repository = repository

    async def get_or_create_incident(self, alert: AltertManagerAlert) -> tuple[Incident, bool]:
        existing = await self.repository.get_active_by_fingerprint(alert.fingerprint)

        if existing != None:
            return Incident.model_validate(existing), False

        record = IncidentRecord(
                    id=uuid4(),
                    alert_fingerprint=alert.fingerprint,
                    title=alert.labels.get("alertname", "No title"),
                    service=alert.labels.get("service", "Unknown service"),
                    severity=alert.labels.get("severity", "Unknown severity"),
                    summary=alert.annotations.get("summary", "No summary"),
                    status="open",
                    created_at=datetime.now(timezone.utc),
                    alert_started_at=alert.startsAt,
                    alert_labels=alert.labels,
                    alert_annotations=alert.annotations,
                )

        saved = await self.repository.insert_if_absent(record)

        if saved is not None:
            return Incident.model_validate(saved), True

        existing = await self.repository.get_active_by_fingerprint(
            alert.fingerprint
        )

        if existing is None:
            raise RuntimeError("Conflicting incident could not be found")

        return Incident.model_validate(existing), False

        
        

    async def get_incident(self, incident_id: UUID) -> Incident | None:
        record = await self.repository.get_by_id(incident_id)

        if record is None: 
            return None
        return Incident.model_validate(record)

    async def list_incidents(self) -> list[Incident]:
        records = await self.repository.list_incidents()
        return [Incident.model_validate(record) for record in records]

    async def resolve_incident(self, fingerprint: str) -> Incident | None:
        record = await self.repository.resolve_active_by_fingerprint(fingerprint)

        if record is None:
            return None

        return Incident.model_validate(record)

