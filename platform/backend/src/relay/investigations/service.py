import hashlib
import json
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from relay.alerts.schemas import Alert
from relay.investigations.schemas import (
    CreateInvestigation,
    Investigation,
    InvestigationDetail,
    RunSummary,
)
from relay.models import (
    AlertEventRecord,
    AlertRecord,
    InvestigationAlertRecord,
    InvestigationRecord,
    InvestigationRunRecord,
)


class InvestigationService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, investigation_id: UUID, lock=False):
        statement = select(InvestigationRecord).where(
            InvestigationRecord.id == investigation_id
        )
        if lock:
            statement = statement.with_for_update()
        record = await self.session.scalar(statement)
        if record is None:
            raise HTTPException(404, "Investigation not found")
        return record

    async def alerts(self, investigation_id):
        return list(
            await self.session.scalars(
                select(AlertRecord)
                .join(InvestigationAlertRecord)
                .where(InvestigationAlertRecord.investigation_id == investigation_id)
                .order_by(AlertRecord.id)
            )
        )

    async def latest_run(self, investigation_id):
        return await self.session.scalar(
            select(InvestigationRunRecord)
            .where(InvestigationRunRecord.investigation_id == investigation_id)
            .order_by(InvestigationRunRecord.number.desc())
            .limit(1)
        )

    async def representation(self, record, detail=False):
        latest = await self.latest_run(record.id)
        values = Investigation.model_validate(record).model_dump() | {
            "latest_run": RunSummary.model_validate(latest) if latest else None
        }
        if detail:
            return InvestigationDetail(
                **values,
                alerts=[Alert.model_validate(a) for a in await self.alerts(record.id)],
            )
        return Investigation(**values)

    async def create(self, payload: CreateInvestigation, request_key: UUID):
        await self.session.execute(
            select(func.pg_advisory_xact_lock(int(request_key.int % (2**63))))
        )
        digest = hashlib.sha256(
            json.dumps(payload.model_dump(mode="json"), sort_keys=True).encode()
        ).hexdigest()
        alerts = list(
            await self.session.scalars(
                select(AlertRecord)
                .where(AlertRecord.id.in_(payload.alert_ids))
                .order_by(AlertRecord.id)
            )
        )
        if len(alerts) != len(payload.alert_ids):
            raise HTTPException(422, "One or more selected alerts do not exist")
        result = await self.session.execute(
            insert(InvestigationRecord)
            .values(
                id=uuid4(),
                title=payload.title or f"Investigation: {alerts[0].title}"[:255],
                window_start=payload.window_start,
                window_end=payload.window_end,
                request_key=request_key,
                request_hash=digest,
            )
            .on_conflict_do_nothing(index_elements=[InvestigationRecord.request_key])
            .returning(InvestigationRecord)
        )
        record = result.scalar_one_or_none()
        if record is None:
            record = await self.session.scalar(
                select(InvestigationRecord).where(
                    InvestigationRecord.request_key == request_key
                )
            )
            if record.request_hash != digest:
                raise HTTPException(
                    409,
                    "Request key was already used for different investigation inputs",
                )
            return record
        used = await self.session.scalar(
            select(InvestigationRunRecord).where(
                InvestigationRunRecord.request_key == request_key
            )
        )
        if used:
            raise HTTPException(409, "Request key belongs to another operation")
        self.session.add_all(
            [
                InvestigationAlertRecord(investigation_id=record.id, alert_id=a.id)
                for a in alerts
            ]
        )
        await self.session.flush()
        await self.queue_run(record, alerts, request_key)
        return record

    async def queue_run(self, record, alerts, request_key):
        previous = await self.latest_run(record.id)
        if previous and previous.status in ("queued", "running"):
            raise HTTPException(409, "An investigation run is already active")
        observations = []
        for alert in alerts:
            first_firing = await self.session.scalar(
                select(AlertEventRecord)
                .where(
                    AlertEventRecord.alert_id == alert.id,
                    AlertEventRecord.status == "firing",
                )
                .order_by(AlertEventRecord.received_at, AlertEventRecord.id)
                .limit(1)
            )
            observations.append(
                {
                    "alert_id": str(alert.id),
                    "event_received_at": first_firing.received_at.isoformat()
                    if first_firing
                    else None,
                    "deployment_evidence": first_firing.deployment_evidence
                    if first_firing
                    else None,
                }
            )
        snapshot = {
            "alerts": [Alert.model_validate(a).model_dump(mode="json") for a in alerts],
            "deployment_observations": observations,
            "window_start": record.window_start.isoformat(),
            "window_end": record.window_end.isoformat(),
        }
        run = InvestigationRunRecord(
            investigation_id=record.id,
            number=(previous.number + 1) if previous else 1,
            request_key=request_key,
            status="queued",
            input_snapshot=snapshot,
        )
        self.session.add(run)
        record.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        return run

    async def rerun(self, investigation_id, request_key):
        await self.session.execute(
            select(func.pg_advisory_xact_lock(int(request_key.int % (2**63))))
        )
        record = await self.get(investigation_id, lock=True)
        existing = await self.session.scalar(
            select(InvestigationRunRecord).where(
                InvestigationRunRecord.request_key == request_key
            )
        )
        if existing:
            if existing.investigation_id != investigation_id:
                raise HTTPException(409, "Request key belongs to another investigation")
            return existing
        return await self.queue_run(record, await self.alerts(record.id), request_key)
