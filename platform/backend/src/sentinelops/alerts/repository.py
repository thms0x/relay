from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from sentinelops.models import AlertEventRecord, AlertRecord


class AlertRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_alerts(self) -> list[AlertRecord]:
        result = await self.session.execute(select(AlertRecord))
        return list(result.scalars().all())

    async def get_by_id(self, alert_id: UUID) -> AlertRecord | None:
        return await self.session.get(AlertRecord, alert_id)

    async def get_occurrence_for_update(
        self, fingerprint: str, started_at: datetime
    ) -> AlertRecord:
        result = await self.session.execute(
            select(AlertRecord)
            .where(
                AlertRecord.fingerprint == fingerprint,
                AlertRecord.started_at == started_at,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one()

    async def insert_if_absent(self, record: AlertRecord) -> AlertRecord | None:
        statement = (
            insert(AlertRecord)
            .values(
                id=record.id,
                fingerprint=record.fingerprint,
                title=record.title,
                service=record.service,
                severity=record.severity,
                summary=record.summary,
                status=record.status,
                created_at=record.created_at,
                started_at=record.started_at,
                ended_at=record.ended_at,
                resolved_at=record.resolved_at,
                first_received_at=record.first_received_at,
                last_received_at=record.last_received_at,
                labels=record.labels,
                annotations=record.annotations,
            )
            .on_conflict_do_nothing(constraint="uq_alerts_occurrence")
            .returning(AlertRecord)
        )
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def add_event(self, event: AlertEventRecord) -> None:
        self.session.add(event)
        await self.session.flush()

    async def list_events(self, alert_id: UUID) -> list[AlertEventRecord]:
        result = await self.session.execute(
            select(AlertEventRecord)
            .where(AlertEventRecord.alert_id == alert_id)
            .order_by(AlertEventRecord.received_at, AlertEventRecord.id)
        )
        return list(result.scalars().all())
