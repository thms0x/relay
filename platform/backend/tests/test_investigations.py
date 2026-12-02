import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from db_case import PostgreSQLCase
from fastapi import FastAPI, HTTPException
from sqlalchemy import func, inspect, select, text, update
from sqlalchemy.exc import IntegrityError

from relay.investigations.jobs import LeaseLost, RunStore, claim_run
from relay.investigations.schemas import CreateInvestigation
from relay.investigations.service import InvestigationService
from relay.models import (
    AlertRecord,
    Base,
    InvestigationAlertRecord,
    InvestigationEvidenceRecord,
    InvestigationRecord,
    InvestigationRunRecord,
)


class InvestigationTests(PostgreSQLCase):
    async def create_case(self, alert_ids=None, key=None, **changes):
        if alert_ids is None:
            alert, _ = await self.deliver()
            alert_ids = [alert.id]
        payload = CreateInvestigation(
            alert_ids=alert_ids,
            window_start="2026-11-15T09:55:00Z",
            window_end="2026-11-15T10:05:00Z",
            **changes,
        )
        async with self.sessions.begin() as session:
            case = await InvestigationService(session).create(payload, key or uuid4())
            run = await InvestigationService(session).latest_run(case.id)
            return case.id, run.id

    async def count(self, model):
        async with self.sessions() as session:
            return await session.scalar(select(func.count()).select_from(model))

    async def run_record(self, run_id):
        async with self.sessions() as session:
            return await session.get(InvestigationRunRecord, run_id)

    async def test_direct_alert_service_does_not_create_investigation(self):
        await self.deliver()
        self.assertEqual(await self.count(AlertRecord), 1)
        self.assertEqual(await self.count(InvestigationRecord), 0)
        self.assertEqual(await self.count(InvestigationRunRecord), 0)

    async def test_cases_reuse_alerts_and_snapshot_inputs(self):
        first, _ = await self.deliver()
        second, _ = await self.deliver(
            fingerprint="inventory", labels={"service": "inventory"}
        )
        case_id, run_id = await self.create_case([first.id, second.id])
        other_id, _ = await self.create_case([first.id])
        self.assertNotEqual(case_id, other_id)
        self.assertEqual(await self.count(AlertRecord), 2)
        self.assertEqual(await self.count(InvestigationAlertRecord), 3)
        await self.deliver("resolved")
        run = await self.run_record(run_id)
        self.assertEqual(len(run.input_snapshot["alerts"]), 2)
        self.assertTrue(
            all(a["status"] == "firing" for a in run.input_snapshot["alerts"])
        )

    async def test_run_snapshots_first_firing_deployment_observation(self):
        first_observation = {
            "status": "observed",
            "service": "checkout",
            "observed_at": "2026-11-15T10:00:06+00:00",
            "deployment": {"desired_image": "old-image"},
        }
        alert, _ = await self.deliver(deployment_evidence=first_observation)
        await self.deliver(
            deployment_evidence={
                "status": "observed",
                "deployment": {"desired_image": "new-image"},
            }
        )
        _, run_id = await self.create_case([alert.id])
        run = await self.run_record(run_id)
        observation = run.input_snapshot["deployment_observations"][0]
        self.assertEqual(observation["alert_id"], str(alert.id))
        self.assertEqual(observation["deployment_evidence"], first_observation)
        self.assertIsNotNone(observation["event_received_at"])

    async def test_concurrent_creation_is_idempotent(self):
        alert, _ = await self.deliver()
        key = uuid4()
        results = await asyncio.wait_for(
            asyncio.gather(*(self.create_case([alert.id], key) for _ in range(8))), 20
        )
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(await self.count(InvestigationRecord), 1)
        self.assertEqual(await self.count(InvestigationRunRecord), 1)
        self.assertEqual(await self.count(InvestigationAlertRecord), 1)

    async def test_request_key_conflict_and_missing_alert_roll_back(self):
        alert, _ = await self.deliver()
        key = uuid4()
        await self.create_case([alert.id], key)
        with self.assertRaises(HTTPException) as error:
            await self.create_case([alert.id], key, title="Different inputs")
        self.assertEqual(error.exception.status_code, 409)
        with self.assertRaises(HTTPException) as error:
            await self.create_case([uuid4()])
        self.assertEqual(error.exception.status_code, 422)
        self.assertEqual(await self.count(InvestigationRecord), 1)

    async def test_active_run_is_enforced_and_rerun_retains_history(self):
        case_id, run_id = await self.create_case()
        async with self.sessions.begin() as session:
            with self.assertRaises(HTTPException) as error:
                await InvestigationService(session).rerun(case_id, uuid4())
            self.assertEqual(error.exception.status_code, 409)
        claimed = await claim_run(self.sessions)
        store = RunStore(self.sessions, claimed.id, claimed.worker_token)
        await store.finish(
            analysis="Original report", model="test-model", usage={"total_tokens": 10}
        )
        await self.deliver("resolved")
        key = uuid4()

        async def rerun():
            async with self.sessions.begin() as session:
                run = await InvestigationService(session).rerun(case_id, key)
                return run.id

        results = await asyncio.wait_for(
            asyncio.gather(*(rerun() for _ in range(6))), 20
        )
        self.assertEqual(len(set(results)), 1)
        new = await self.run_record(results[0])
        old = await self.run_record(run_id)
        self.assertEqual((new.number, new.status), (2, "queued"))
        self.assertEqual(new.input_snapshot["alerts"][0]["status"], "resolved")
        self.assertEqual(old.analysis, "Original report")
        self.assertEqual(old.input_snapshot["alerts"][0]["status"], "firing")

    async def test_database_constraint_rejects_second_active_run(self):
        case_id, _ = await self.create_case()
        async with self.sessions() as session:
            session.add(
                InvestigationRunRecord(
                    investigation_id=case_id,
                    number=2,
                    request_key=uuid4(),
                    status="queued",
                    input_snapshot={},
                )
            )
            with self.assertRaises(IntegrityError):
                await session.flush()
            await session.rollback()

    async def test_request_keys_cannot_cross_operations(self):
        first, _ = await self.deliver()
        case_id, run_id = await self.create_case([first.id])
        key = uuid4()
        other_case, _ = await self.create_case([first.id], key)
        async with self.sessions.begin() as session:
            with self.assertRaises(HTTPException) as error:
                await InvestigationService(session).rerun(case_id, key)
            self.assertEqual(error.exception.status_code, 409)
        claimed = await claim_run(self.sessions)
        await RunStore(self.sessions, claimed.id, claimed.worker_token).finish(
            analysis="Done"
        )
        async with self.sessions.begin() as session:
            run = await InvestigationService(session).rerun(case_id, uuid4())
            run_key = run.request_key
        with self.assertRaises(HTTPException) as error:
            await self.create_case([first.id], run_key)
        self.assertEqual(error.exception.status_code, 409)
        self.assertNotEqual(case_id, other_case)
        self.assertEqual((await self.run_record(run_id)).status, "completed")

    async def test_concurrent_workers_claim_distinct_runs(self):
        await self.create_case()
        await self.create_case()
        claims = await asyncio.wait_for(
            asyncio.gather(*(claim_run(self.sessions) for _ in range(5))), 20
        )
        claimed = [run for run in claims if run]
        self.assertEqual(len(claimed), 2)
        self.assertEqual(len({run.id for run in claimed}), 2)

    async def test_heartbeat_and_expired_lease_fence_late_results(self):
        _, run_id = await self.create_case()
        run = await claim_run(self.sessions)
        store = RunStore(self.sessions, run.id, run.worker_token)
        await store.heartbeat()
        async with self.sessions.begin() as session:
            await session.execute(
                update(InvestigationRunRecord)
                .where(InvestigationRunRecord.id == run_id)
                .values(heartbeat_at=datetime.now(timezone.utc) - timedelta(seconds=91))
            )
        self.assertIsNone(await claim_run(self.sessions))
        self.assertEqual((await self.run_record(run_id)).status, "failed")
        for operation in (
            store.heartbeat(),
            store.finish(analysis="Late report"),
            store.start_step("test", "late", {}),
        ):
            with self.assertRaises(LeaseLost):
                await operation
        self.assertIsNone((await self.run_record(run_id)).analysis)

    async def test_worker_saves_report_and_failed_run_keeps_partial_evidence(self):
        from relay.investigator.worker import process_one

        _, successful = await self.create_case()

        async def good(snapshot, store):
            await store.metadata(
                "groq:stub", {"input_tokens": 3, "output_tokens": 2, "total_tokens": 5}
            )
            await store.capture(
                "test",
                "sample",
                {"query": "sample"},
                lambda: asyncio.sleep(0, result={"value": 42}),
            )
            return {"analysis": "Saved report"}

        self.assertTrue(await process_one(self.sessions, good))
        saved = await self.run_record(successful)
        self.assertEqual(
            (saved.status, saved.analysis, saved.model),
            ("completed", "Saved report", "groq:stub"),
        )
        self.assertEqual(saved.usage["total_tokens"], 5)
        _, failed = await self.create_case()

        async def bad(snapshot, store):
            await store.capture(
                "test", "first", {}, lambda: asyncio.sleep(0, result={"value": 1})
            )

            async def fail():
                raise ValueError("synthetic failure")

            await store.capture("test", "second", {}, fail)

        self.assertTrue(await process_one(self.sessions, bad))
        self.assertEqual((await self.run_record(failed)).status, "failed")
        async with self.sessions() as session:
            steps = list(
                await session.scalars(
                    select(InvestigationEvidenceRecord)
                    .where(InvestigationEvidenceRecord.run_id == failed)
                    .order_by(InvestigationEvidenceRecord.sequence)
                )
            )
        self.assertEqual(steps[0].result, {"value": 1})
        self.assertEqual(steps[1].error["type"], "ValueError")
        self.assertTrue(all(step.finished_at for step in steps))
        self.assertFalse(await process_one(self.sessions, good))

    async def test_worker_cancellation_marks_interrupted_and_retains_steps(self):
        from relay.investigator.worker import process_one

        _, run_id = await self.create_case()
        started = asyncio.Event()

        async def blocked(snapshot, store):
            await store.start_step("test", "pending", {})
            started.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(process_one(self.sessions, blocked))
        await asyncio.wait_for(started.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        saved = await self.run_record(run_id)
        self.assertEqual(saved.status, "failed")
        self.assertEqual(saved.error["type"], "worker_interrupted")
        self.assertEqual(await self.count(InvestigationEvidenceRecord), 1)

    async def test_api_roundtrip_validation_and_cross_case_run_access(self):
        from relay.alerts.router import router as alert_router
        from relay.database import get_db
        from relay.investigations.router import router as investigation_router

        test_app = FastAPI()
        test_app.include_router(alert_router)
        test_app.include_router(investigation_router)

        async def db():
            async with self.sessions() as session:
                yield session

        test_app.dependency_overrides[get_db] = db
        alert, _ = await self.deliver()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=test_app), base_url="http://test"
        ) as client:
            payload = {
                "alert_ids": [str(alert.id)],
                "window_start": "2026-11-15T09:55:00Z",
                "window_end": "2026-11-15T10:05:00Z",
            }
            for changes in (
                {"alert_ids": []},
                {"window_end": "2026-11-15T09:55:00Z"},
                {"window_start": "2026-11-15T09:55:00"},
                {"window_end": "2026-11-17T10:00:00Z"},
            ):
                response = await client.post(
                    "/investigations",
                    json=payload | changes,
                    headers={"Idempotency-Key": str(uuid4())},
                )
                self.assertEqual(response.status_code, 422)
            self.assertEqual(
                (await client.post("/investigations", json=payload)).status_code, 422
            )
            key = str(uuid4())
            response = await client.post(
                "/investigations", json=payload, headers={"Idempotency-Key": key}
            )
            self.assertEqual(response.status_code, 202)
            case_id = response.json()["id"]
            run_id = response.json()["latest_run"]["id"]
            self.assertEqual(response.headers["location"], f"/investigations/{case_id}")
            repeated = await client.post(
                "/investigations", json=payload, headers={"Idempotency-Key": key}
            )
            self.assertEqual(repeated.json()["id"], case_id)
            self.assertEqual((await client.get("/incidents")).status_code, 404)
            self.assertEqual(
                (await client.get("/alerts")).json()[0]["id"], str(alert.id)
            )
            self.assertEqual(len((await client.get("/investigations")).json()), 1)
            linked = await client.get(
                "/investigations", params={"alert_id": str(alert.id)}
            )
            self.assertEqual([item["id"] for item in linked.json()], [case_id])
            missing = await client.get(
                "/investigations", params={"alert_id": str(uuid4())}
            )
            self.assertEqual(missing.json(), [])
            self.assertEqual(
                len((await client.get(f"/investigations/{case_id}/runs")).json()), 1
            )
            self.assertEqual(
                (await client.get(f"/investigations/{case_id}/runs/{run_id}")).json()[
                    "status"
                ],
                "queued",
            )
            self.assertEqual(
                (
                    await client.get(
                        f"/investigations/{case_id}/runs/{run_id}/evidence"
                    )
                ).json(),
                [],
            )
            self.assertEqual(
                (
                    await client.get(f"/investigations/{uuid4()}/runs/{run_id}")
                ).status_code,
                404,
            )

    async def test_completed_report_and_evidence_are_readable_from_fresh_http_requests(
        self,
    ):
        from relay.database import get_db
        from relay.investigations.router import router

        case_id, run_id = await self.create_case()
        run = await claim_run(self.sessions)
        store = RunStore(self.sessions, run.id, run.worker_token)
        await store.capture(
            "prometheus",
            "example",
            {"query": "up"},
            lambda: asyncio.sleep(0, result={"value": 42}),
        )
        await store.finish(
            analysis="Persistent report", model="test:model", usage={"total_tokens": 5}
        )
        app = FastAPI()
        app.include_router(router)

        async def db():
            async with self.sessions() as session:
                yield session

        app.dependency_overrides[get_db] = db
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(f"/investigations/{case_id}/runs/{run_id}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["analysis"], "Persistent report")
            self.assertEqual(response.json()["usage"], {"total_tokens": 5})
            evidence = await client.get(
                f"/investigations/{case_id}/runs/{run_id}/evidence"
            )
            self.assertEqual(evidence.json()[0]["result"], {"value": 42})
            summary = await client.get(f"/investigations/{case_id}/runs")
            self.assertNotIn("analysis", summary.json()[0])
            self.assertNotIn("input_snapshot", summary.json()[0])

    async def test_migrations_preserve_ids_events_and_match_fresh_schema(self):
        def structure(connection):
            inspector = inspect(connection)
            return {
                name: {
                    "columns": sorted(
                        (c["name"], str(c["type"]), c["nullable"], c["default"])
                        for c in inspector.get_columns(name)
                    ),
                    "primary_key": inspector.get_pk_constraint(name)[
                        "constrained_columns"
                    ],
                    "unique": sorted(
                        tuple(c["column_names"])
                        for c in inspector.get_unique_constraints(name)
                    ),
                    "indexes": sorted(
                        (
                            i["name"],
                            tuple(i["column_names"]),
                            i["unique"],
                            str(i.get("dialect_options", {})),
                        )
                        for i in inspector.get_indexes(name)
                    ),
                    "foreign_keys": sorted(
                        (
                            tuple(k["constrained_columns"]),
                            k["referred_table"],
                            tuple(k["referred_columns"]),
                        )
                        for k in inspector.get_foreign_keys(name)
                    ),
                    "checks": sorted(
                        c["sqltext"] for c in inspector.get_check_constraints(name)
                    ),
                }
                for name in inspector.get_table_names()
            }

        # Compare the upgraded schema with a fresh current schema as well as
        # preserving legacy alert IDs, event IDs, and payloads.
        async with self.engine.begin() as connection:
            expected = await connection.run_sync(structure)
            await connection.run_sync(Base.metadata.drop_all)
            await connection.execute(
                text("""CREATE TABLE incidents (
                id uuid PRIMARY KEY, alert_fingerprint varchar(128) NOT NULL,
                title varchar(255) NOT NULL, service varchar(100) NOT NULL,
                severity varchar(50) NOT NULL, summary varchar NOT NULL,
                status varchar(30) NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
                alert_started_at timestamptz, alert_labels jsonb, alert_annotations jsonb)""")
            )
            await connection.execute(
                text(
                    "CREATE UNIQUE INDEX uq_incidents_active_fingerprint ON incidents (alert_fingerprint) WHERE status <> 'resolved'"
                )
            )
        folder = Path(__file__).parents[1] / "migrations"
        alert_id, event_id = uuid4(), uuid4()
        async with self.engine.connect() as connection:
            raw = await connection.get_raw_connection()
            await raw.driver_connection.execute(
                (folder / "001_alert_occurrences.sql").read_text()
            )
            await raw.driver_connection.execute(
                "INSERT INTO incidents (id, alert_fingerprint,title,service,severity,summary,status,alert_labels,alert_annotations,first_received_at,last_received_at) VALUES ($1,'fp','title','service','high','summary','open','{}','{}',now(),now())",
                alert_id,
            )
            await raw.driver_connection.execute(
                "INSERT INTO incident_events (id,incident_id,status,outcome,received_at,alert_labels,alert_annotations) VALUES ($1,$2,'firing','opened',now(),'{\"service\":\"service\"}','{}')",
                event_id,
                alert_id,
            )
            await raw.driver_connection.execute(
                (folder / "002_investigations.sql").read_text()
            )
            await raw.driver_connection.execute(
                (folder / "003_alert_deployment_evidence.sql").read_text()
            )
        async with self.engine.connect() as connection:
            self.assertEqual(await connection.run_sync(structure), expected)
        saved = (await self.records())[0]
        self.assertEqual(saved.id, alert_id)
        self.assertEqual(saved.status, "firing")
        events = await self.events(alert_id)
        self.assertEqual(events[0].id, event_id)
        self.assertEqual(events[0].labels, {"service": "service"})
        self.assertIsNone(events[0].deployment_evidence)
        self.assertEqual(await self.count(InvestigationRecord), 0)
        case_id, run_id = await self.create_case([alert_id])
        self.assertEqual((await self.run_record(run_id)).investigation_id, case_id)
