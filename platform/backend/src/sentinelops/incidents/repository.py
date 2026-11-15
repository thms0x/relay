from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert
from sentinelops.models import IncidentRecord

class IncidentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_incidents(self) -> list[IncidentRecord]:
        result = await self.session.execute(select(IncidentRecord))
        return list(result.scalars().all())

    async def get_by_id(self, incident_id: UUID) -> IncidentRecord | None:
        return await self.session.get(IncidentRecord, incident_id)

    async def get_active_by_fingerprint(self, fingerprint: str) -> IncidentRecord | None:
        result = await self.session.execute(
            select(IncidentRecord).where(
                IncidentRecord.alert_fingerprint == fingerprint,
                IncidentRecord.status != "resolved"
            )
        )
        return result.scalar_one_or_none()

    async def resolve_active_by_fingerprint(self, fingerprint: str) -> IncidentRecord | None:
        statement = (
            update(IncidentRecord)
            .where(
                IncidentRecord.alert_fingerprint == fingerprint,
                IncidentRecord.status != "resolved"
            )
            .values(status="resolved")
            .returning(IncidentRecord)
        )
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def add_incident(self, incident: IncidentRecord) -> IncidentRecord:
        self.session.add(incident)
        await self.session.flush()
        await self.session.refresh(incident)
        return incident


    async def insert_if_absent(
        self,
        record: IncidentRecord,
    ) -> IncidentRecord | None:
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
                alert_started_at=record.alert_started_at,
                alert_labels=record.alert_labels,
                alert_annotations=record.alert_annotations,
            )
            .on_conflict_do_nothing(
                index_elements=[IncidentRecord.alert_fingerprint],
                index_where=text("status <> 'resolved'"),
            )
            .returning(IncidentRecord)
        )

        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

        
