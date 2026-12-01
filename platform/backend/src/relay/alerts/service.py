from datetime import datetime, timezone
from uuid import UUID, uuid4

from relay.alerts.repository import AlertRepository
from relay.alerts.schemas import Alert, AlertEvent, AltertManagerAlert
from relay.models import AlertEventRecord, AlertRecord


class AlertService:
    def __init__(self, repository: AlertRepository):
        self.repository = repository

    async def process_alert(
        self,
        alert: AltertManagerAlert,
        received_at: datetime | None = None,
        deployment_evidence: dict | None = None,
    ) -> tuple[Alert, bool]:
        received_at = received_at or datetime.now(timezone.utc)
        resolved = alert.status == "resolved"
        record = AlertRecord(
            id=uuid4(),
            fingerprint=alert.fingerprint,
            title=alert.labels.get("alertname", "No title"),
            service=alert.labels.get("service", "Unknown service"),
            severity=alert.labels.get("severity", "Unknown severity"),
            summary=alert.annotations.get("summary", "No summary"),
            status="resolved" if resolved else "firing",
            created_at=received_at,
            started_at=alert.startsAt,
            ended_at=alert.endsAt,
            resolved_at=received_at if resolved else None,
            first_received_at=received_at,
            last_received_at=received_at,
            labels=alert.labels,
            annotations=alert.annotations,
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
                "duplicate" if resolved and saved.ended_at == alert.endsAt else "stale"
            )
        elif resolved:
            saved.status = "resolved"
            saved.ended_at = alert.endsAt
            saved.resolved_at = received_at
            outcome = "resolved"
        else:
            outcome = "duplicate"

        saved.first_received_at = min(saved.first_received_at, received_at)
        saved.last_received_at = max(saved.last_received_at, received_at)
        await self.repository.add_event(
            AlertEventRecord(
                alert_id=saved.id,
                status=alert.status,
                outcome=outcome,
                ended_at=alert.endsAt,
                received_at=received_at,
                labels=alert.labels,
                annotations=alert.annotations,
                deployment_evidence=deployment_evidence,
            )
        )
        return Alert.model_validate(saved), inserted and not resolved

    async def get_alert(self, alert_id: UUID) -> Alert | None:
        record = await self.repository.get_by_id(alert_id)
        return Alert.model_validate(record) if record is not None else None

    async def list_alerts(self) -> list[Alert]:
        records = await self.repository.list_alerts()
        return [Alert.model_validate(record) for record in records]

    async def list_events(self, alert_id: UUID) -> list[AlertEvent]:
        records = await self.repository.list_events(alert_id)
        return [AlertEvent.model_validate(record) for record in records]
