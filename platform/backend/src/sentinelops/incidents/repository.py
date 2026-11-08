from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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

    async def add_incident(self, incident: IncidentRecord) -> IncidentRecord:
        self.session.add(incident)
        await self.session.flush()
        await self.session.refresh(incident)
        return incident

