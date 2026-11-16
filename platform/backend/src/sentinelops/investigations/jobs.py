from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, select, update

from sentinelops.models import (
    InvestigationEvidenceRecord,
    InvestigationRecord,
    InvestigationRunRecord,
)


class LeaseLost(RuntimeError):
    pass


class RunStore:
    def __init__(self, sessions, run_id, token):
        self.sessions, self.run_id, self.token = sessions, run_id, token

    async def locked_run(self, session):
        run = await session.scalar(
            select(InvestigationRunRecord)
            .where(
                InvestigationRunRecord.id == self.run_id,
                InvestigationRunRecord.worker_token == self.token,
                InvestigationRunRecord.status == "running",
            )
            .with_for_update()
        )
        if run is None:
            raise LeaseLost("Run no longer owned by this worker")
        return run

    async def start_step(self, source, name, arguments):
        async with self.sessions.begin() as session:
            await self.locked_run(session)
            sequence = (
                await session.scalar(
                    select(func.max(InvestigationEvidenceRecord.sequence)).where(
                        InvestigationEvidenceRecord.run_id == self.run_id
                    )
                )
                or 0
            ) + 1
            step = InvestigationEvidenceRecord(
                run_id=self.run_id,
                sequence=sequence,
                source=source,
                name=name,
                arguments=arguments,
                result=None,
                error=None,
                started_at=datetime.now(timezone.utc),
            )
            session.add(step)
            await session.flush()
            return step.id

    async def finish_step(self, step_id, result=None, error=None):
        async with self.sessions.begin() as session:
            await self.locked_run(session)
            step = await session.get(InvestigationEvidenceRecord, step_id)
            if step is None or step.run_id != self.run_id:
                raise LeaseLost("Evidence does not belong to the run")
            step.result, step.error, step.finished_at = (
                result,
                error,
                datetime.now(timezone.utc),
            )

    async def capture(self, source, name, arguments, operation):
        step_id = await self.start_step(source, name, arguments)
        try:
            result = await operation()
        except Exception as exc:
            await self.finish_step(
                step_id,
                error={
                    "type": type(exc).__name__,
                    "message": "Evidence collection failed",
                },
            )
            raise
        await self.finish_step(step_id, result=result)
        return result

    async def metadata(self, model, usage=None):
        async with self.sessions.begin() as session:
            run = await self.locked_run(session)
            run.model = model
            if usage:
                totals = dict(run.usage or {})
                for key in ("input_tokens", "output_tokens", "total_tokens"):
                    totals[key] = totals.get(key, 0) + (usage.get(key) or 0)
                totals["calls"] = totals.get("calls", 0) + 1
                run.usage = totals

    async def heartbeat(self):
        async with self.sessions.begin() as session:
            run = await self.locked_run(session)
            run.heartbeat_at = datetime.now(timezone.utc)

    async def finish(self, *, analysis=None, model=None, usage=None, error=None):
        async with self.sessions.begin() as session:
            run = await self.locked_run(session)
            run.status = "failed" if error else "completed"
            run.analysis, run.error = analysis, error
            if model is not None:
                run.model = model
            if usage is not None:
                run.usage = usage
            run.finished_at = datetime.now(timezone.utc)
            case = await session.get(InvestigationRecord, run.investigation_id)
            case.updated_at = run.finished_at


async def claim_run(sessions):
    now = datetime.now(timezone.utc)
    async with sessions.begin() as session:
        await session.execute(
            update(InvestigationRunRecord)
            .where(
                InvestigationRunRecord.status == "running",
                InvestigationRunRecord.heartbeat_at < now - timedelta(seconds=90),
            )
            .values(
                status="failed",
                finished_at=now,
                error={
                    "type": "worker_interrupted",
                    "message": "Worker stopped responding; start another run to retry.",
                },
            )
        )
        run = await session.scalar(
            select(InvestigationRunRecord)
            .where(InvestigationRunRecord.status == "queued")
            .order_by(InvestigationRunRecord.created_at, InvestigationRunRecord.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if run is None:
            return None
        run.status, run.started_at, run.heartbeat_at, run.worker_token = (
            "running",
            now,
            now,
            uuid4(),
        )
        await session.flush()
        return run
