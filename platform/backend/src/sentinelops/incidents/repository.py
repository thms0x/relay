from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from sentinelops.models import IncidentEventRecord, IncidentRecord


class IncidentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_incidents(self) -> list[IncidentRecord]:
        result = await self.session.execute(select(IncidentRecord))
        return list(result.scalars().all())

    async def get_by_id(self, incident_id: UUID) -> IncidentRecord | None:
        return await self.session.get(IncidentRecord, incident_id)

    async def get_occurrence_for_update(
        self, fingerprint: str, started_at: datetime
    ) -> IncidentRecord:
        result = await self.session.execute(
            select(IncidentRecord)
            .where(
                IncidentRecord.alert_fingerprint == fingerprint,
                IncidentRecord.alert_started_at == started_at,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one()

    async def insert_if_absent(self, record: IncidentRecord) -> IncidentRecord | None:
        statement = (
            insert(IncidentRecord)
            .values(
                id=record.id,
                alert_fingerprint=record.alert_fingerprint,
                title=record.title,
                service=record.service,
                severity=record.severity,
                summary=record.summary,
                status=record.status,
                created_at=record.created_at,
                alert_started_at=record.alert_started_at,
                alert_ended_at=record.alert_ended_at,
                resolved_at=record.resolved_at,
                first_received_at=record.first_received_at,
                last_received_at=record.last_received_at,
                alert_labels=record.alert_labels,
                alert_annotations=record.alert_annotations,
            )
            .on_conflict_do_nothing(constraint="uq_incidents_occurrence")
            .returning(IncidentRecord)
        )
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def add_event(self, event: IncidentEventRecord) -> None:
        self.session.add(event)
        await self.session.flush()

    async def list_events(self, incident_id: UUID) -> list[IncidentEventRecord]:
        result = await self.session.execute(
            select(IncidentEventRecord)
            .where(IncidentEventRecord.incident_id == incident_id)
            .order_by(IncidentEventRecord.received_at, IncidentEventRecord.id)
        )
        return list(result.scalars().all())
