import asyncio
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_alert_schemas import alert_payload

from sentinelops.incidents.repository import IncidentRepository
from sentinelops.incidents.schemas import AltertManagerAlert
from sentinelops.incidents.service import IncidentService
from sentinelops.models import Base, IncidentEventRecord, IncidentRecord

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "Set TEST_DATABASE_URL to run against PostgreSQL")
class AlertLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = f"test_alerts_{uuid4().hex}"
        self.admin = create_async_engine(DATABASE_URL)
        async with self.admin.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{self.schema}"'))
        self.engine = create_async_engine(
            DATABASE_URL,
            connect_args={"server_settings": {"search_path": self.schema}},
        )
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def asyncTearDown(self):
        await self.engine.dispose()
        async with self.admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
        await self.admin.dispose()

    async def deliver(self, status="firing", received_at=None, **changes):
        alert = AltertManagerAlert.model_validate(alert_payload(status, **changes))
        async with self.sessions.begin() as session:
            return await IncidentService(IncidentRepository(session)).process_alert(
                alert, received_at
            )

    async def records(self):
        async with self.sessions() as session:
            return list((await session.scalars(select(IncidentRecord))).all())

    async def events(self, incident_id):
        async with self.sessions() as session:
            return await IncidentRepository(session).list_events(incident_id)

    async def test_duplicate_deliveries_retain_identity_and_resolution_time(self):
        first_receipt = datetime.now(timezone.utc)
        opened, created = await self.deliver(received_at=first_receipt)
        duplicate, duplicate_created = await self.deliver(
            received_at=first_receipt + timedelta(seconds=1)
        )
        resolved, _ = await self.deliver(
            "resolved", received_at=first_receipt + timedelta(seconds=2)
        )
        repeated, _ = await self.deliver(
            "resolved", received_at=first_receipt + timedelta(seconds=3)
        )
        self.assertTrue(created)
        self.assertFalse(duplicate_created)
        self.assertEqual(
            {opened.id, duplicate.id, resolved.id, repeated.id}, {opened.id}
        )
        self.assertEqual(resolved.resolved_at, repeated.resolved_at)
        self.assertEqual(repeated.first_received_at, first_receipt)
        self.assertEqual(
            repeated.last_received_at, first_receipt + timedelta(seconds=3)
        )
        self.assertEqual(
            repeated.alert_ended_at.isoformat(), "2026-11-15T10:05:00+00:00"
        )
        events = await self.events(opened.id)
        self.assertEqual(
            [event.outcome for event in events],
            ["opened", "duplicate", "resolved", "duplicate"],
        )
        self.assertEqual(events[0].alert_labels["service"], "checkout")
        self.assertEqual(events[0].alert_annotations["summary"], "Errors increased")

    async def test_delayed_resolution_cannot_close_refiring(self):
        first, _ = await self.deliver()
        await self.deliver("resolved")
        second, created = await self.deliver(startsAt="2026-11-15T10:10:00Z")
        await self.deliver("resolved")
        await self.deliver()  # delayed firing of the already resolved occurrence
        records = {record.id: record for record in await self.records()}
        self.assertTrue(created)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(records[first.id].status, "resolved")
        self.assertEqual(records[second.id].status, "open")
        self.assertEqual((await self.events(first.id))[-1].outcome, "stale")

    async def test_resolved_before_firing_never_reopens_occurrence(self):
        resolved, created = await self.deliver("resolved")
        firing, created_later = await self.deliver()
        self.assertFalse(created)
        self.assertFalse(created_later)
        self.assertEqual(resolved.id, firing.id)
        self.assertEqual(firing.status, "resolved")
        self.assertEqual((await self.events(resolved.id))[-1].outcome, "stale")

    async def test_receipt_bounds_follow_receipt_time_when_processing_is_reordered(
        self,
    ):
        receipt = datetime.now(timezone.utc)
        first, _ = await self.deliver(received_at=receipt)
        earlier, _ = await self.deliver(received_at=receipt - timedelta(seconds=1))
        self.assertEqual(earlier.first_received_at, receipt - timedelta(seconds=1))
        self.assertEqual(earlier.last_received_at, receipt)
        self.assertEqual(first.id, earlier.id)

    async def test_delayed_resolutions_concurrent_with_refiring_leave_new_occurrence_open(
        self,
    ):
        first, _ = await self.deliver("resolved")
        results = await asyncio.wait_for(
            asyncio.gather(
                *(self.deliver("resolved") for _ in range(6)),
                *(self.deliver(startsAt="2026-11-15T10:10:00Z") for _ in range(6)),
            ),
            20,
        )
        records = {record.id: record for record in await self.records()}
        self.assertEqual(len(records), 2)
        self.assertEqual(records[first.id].status, "resolved")
        self.assertEqual(sum(created for _, created in results), 1)
        newer_id = results[-1][0].id
        self.assertNotEqual(first.id, newer_id)
        self.assertEqual(records[newer_id].status, "open")
        self.assertEqual(len(await self.events(first.id)), 7)
        self.assertEqual(len(await self.events(newer_id)), 6)

    async def test_unknown_old_resolution_is_retained_without_closing_newer_alert(self):
        newer, _ = await self.deliver(startsAt="2026-11-15T10:10:00Z")
        older, _ = await self.deliver("resolved")
        self.assertNotEqual(newer.id, older.id)
        records = {record.id: record for record in await self.records()}
        self.assertEqual(records[newer.id].status, "open")
        self.assertEqual(records[older.id].status, "resolved")

    async def test_overlapping_occurrences_resolve_independently(self):
        older, _ = await self.deliver()
        newer, _ = await self.deliver(startsAt="2026-11-15T10:10:00Z")
        await self.deliver("resolved")
        records = {record.id: record for record in await self.records()}
        self.assertEqual(records[older.id].status, "resolved")
        self.assertEqual(records[newer.id].status, "open")

    async def test_conflicting_resolution_is_audited_without_rewriting_end(self):
        first, _ = await self.deliver("resolved")
        conflicting, _ = await self.deliver("resolved", endsAt="2026-11-15T10:06:00Z")
        self.assertEqual(first.alert_ended_at, conflicting.alert_ended_at)
        self.assertEqual(first.resolved_at, conflicting.resolved_at)
        event = (await self.events(first.id))[-1]
        self.assertEqual(event.outcome, "stale")
        self.assertNotEqual(event.alert_ended_at, conflicting.alert_ended_at)

    async def test_concurrent_duplicate_firings_create_one_incident(self):
        results = await asyncio.wait_for(
            asyncio.gather(*(self.deliver() for _ in range(12))), 20
        )
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(len({incident.id for incident, _ in results}), 1)
        self.assertEqual(len(await self.records()), 1)
        self.assertEqual(len(await self.events(results[0][0].id)), 12)

    async def test_concurrent_firings_and_resolutions_finish_resolved(self):
        for _ in range(5):
            fingerprint = uuid4().hex
            results = await asyncio.wait_for(
                asyncio.gather(
                    *(
                        self.deliver(status, fingerprint=fingerprint)
                        for status in ("firing", "resolved") * 4
                    )
                ),
                20,
            )
            incident_id = results[0][0].id
            self.assertEqual(len({incident.id for incident, _ in results}), 1)
            records = {record.id: record for record in await self.records()}
            self.assertEqual(records[incident_id].status, "resolved")
            self.assertEqual(len(await self.events(incident_id)), 8)

    async def test_database_rejects_duplicate_occurrence_even_when_resolved(self):
        existing, _ = await self.deliver("resolved")
        async with self.sessions() as session:
            with self.assertRaises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO incidents (id, alert_fingerprint, title, service, "
                        "severity, summary, status, created_at, alert_started_at, alert_ended_at, "
                        "resolved_at, first_received_at, last_received_at, alert_labels, alert_annotations) "
                        "SELECT :new_id, alert_fingerprint, title, service, "
                        "severity, summary, status, created_at, alert_started_at, alert_ended_at, "
                        "resolved_at, first_received_at, last_received_at, alert_labels, alert_annotations "
                        "FROM incidents WHERE id = :existing_id"
                    ),
                    {"new_id": uuid4(), "existing_id": existing.id},
                )
            await session.rollback()

    async def test_equivalent_timezone_delivery_is_deduplicated(self):
        first, _ = await self.deliver()
        second, created = await self.deliver(startsAt="2026-11-15T11:00:00+01:00")
        self.assertFalse(created)
        self.assertEqual(first.id, second.id)

    async def test_webhook_validation_response_shape_and_event_endpoint(self):
        # Import the router only after a safe test DB URL is available.
        from sentinelops.database import get_db
        from sentinelops.incidents.router import router

        app = FastAPI()
        app.include_router(router)

        async def get_test_db():
            async with self.sessions() as session:
                yield session

        app.dependency_overrides[get_db] = get_test_db
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            invalid = await client.post(
                "/webhooks/alertmanager",
                json={
                    "status": "firing",
                    "alerts": [alert_payload(), alert_payload("unknown")],
                },
            )
            self.assertEqual(invalid.status_code, 422)
            self.assertEqual(await self.records(), [])
            response = await client.post(
                "/webhooks/alertmanager",
                json={"status": "firing", "alerts": [alert_payload(), alert_payload()]},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["created"], 1)
            self.assertEqual(len(response.json()["incidents"]), 2)
            incident_id = response.json()["incidents"][0]["id"]
            events = await client.get(f"/incidents/{incident_id}/events")
            self.assertEqual(events.status_code, 200)
            self.assertEqual(len(events.json()), 2)
            missing = await client.get(f"/incidents/{uuid4()}/events")
            self.assertEqual(missing.status_code, 404)
            resolved = await client.post(
                "/webhooks/alertmanager",
                json={"status": "resolved", "alerts": [alert_payload("resolved")]},
            )
            self.assertEqual(resolved.json(), {"created": 0, "incidents": []})

    async def test_concurrent_reverse_order_batches_do_not_deadlock(self):
        from sentinelops.incidents.router import receive_alert
        from sentinelops.incidents.schemas import AlertManagerWebhook

        async def batch(fingerprints):
            payload = AlertManagerWebhook(
                status="firing",
                alerts=[
                    alert_payload(fingerprint=fingerprint)
                    for fingerprint in fingerprints
                ],
            )
            async with self.sessions() as session:
                result = await receive_alert(payload, session)
                self.assertEqual(
                    [incident.alert_fingerprint for incident in result["incidents"]],
                    fingerprints,
                )
                return result

        results = await asyncio.wait_for(
            asyncio.gather(batch(["a", "b"]), batch(["b", "a"])), 20
        )
        self.assertEqual(sum(result["created"] for result in results), 2)
        self.assertEqual(len(await self.records()), 2)

    async def test_incident_and_event_are_rolled_back_together(self):
        async with self.sessions() as session:
            async with session.begin():
                await IncidentService(IncidentRepository(session)).process_alert(
                    AltertManagerAlert.model_validate(alert_payload())
                )
                await session.rollback()
        self.assertEqual(await self.records(), [])
        async with self.sessions() as session:
            self.assertEqual(
                list(await session.scalars(select(IncidentEventRecord))), []
            )

    async def test_migration_preserves_legacy_rows_and_supports_new_lifecycle(self):
        await self.prepare_legacy_schema()
        async with self.engine.connect() as connection:
            raw = await connection.get_raw_connection()
            await raw.driver_connection.execute(self.migration_sql())
        records = await self.records()
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertEqual(record.first_received_at, record.created_at)
            self.assertEqual(record.last_received_at, record.created_at)
            self.assertIsNone(record.resolved_at)
            self.assertIsNone(record.alert_ended_at)
        legacy = next(record for record in records if record.alert_started_at is None)
        resolved, _ = await self.deliver("resolved")
        newer, _ = await self.deliver(startsAt="2026-11-15T10:10:00Z")
        await self.deliver("resolved")
        records = {record.id: record for record in await self.records()}
        self.assertEqual(records[legacy.id].status, "open")
        self.assertEqual(records[resolved.id].status, "resolved")
        self.assertEqual(records[newer.id].status, "open")

    async def test_migration_rejects_legacy_duplicates_without_losing_data(self):
        await self.prepare_legacy_schema(duplicate=True)
        async with self.engine.connect() as connection:
            raw = await connection.get_raw_connection()
            with self.assertRaisesRegex(Exception, "Duplicate alert occurrences"):
                await raw.driver_connection.execute(self.migration_sql())
            await raw.driver_connection.execute("ROLLBACK")
            count = await connection.scalar(text("SELECT count(*) FROM incidents"))
            self.assertEqual(count, 3)
            columns = await connection.scalar(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_schema = :schema AND table_name = 'incidents' AND column_name = 'resolved_at'"
                ),
                {"schema": self.schema},
            )
            self.assertEqual(columns, 0)
            old_index = await connection.scalar(
                text("SELECT to_regclass('uq_incidents_active_fingerprint')")
            )
            self.assertIsNotNone(old_index)

    def migration_sql(self):
        return (
            Path(__file__).parents[1] / "migrations/001_alert_occurrences.sql"
        ).read_text()

    async def prepare_legacy_schema(self, duplicate=False):
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.execute(
                text("""
                CREATE TABLE incidents (
                    id uuid PRIMARY KEY, alert_fingerprint varchar(128) NOT NULL,
                    title varchar(255) NOT NULL, service varchar(100) NOT NULL,
                    severity varchar(50) NOT NULL, summary varchar NOT NULL,
                    status varchar(30) NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
                    alert_started_at timestamptz, alert_labels jsonb, alert_annotations jsonb
                )
            """)
            )
            await connection.execute(
                text(
                    "CREATE UNIQUE INDEX uq_incidents_active_fingerprint ON incidents "
                    "(alert_fingerprint) WHERE status <> 'resolved'"
                )
            )
            rows = [
                (uuid4(), "legacy", "open", None),
                (
                    uuid4(),
                    "checkout-alert",
                    "open",
                    datetime(2026, 11, 15, 10, tzinfo=timezone.utc),
                ),
            ]
            if duplicate:
                rows.append((uuid4(), "checkout-alert", "resolved", rows[1][3]))
            for incident_id, fingerprint, status, started_at in rows:
                await connection.execute(
                    text(
                        "INSERT INTO incidents (id, alert_fingerprint, title, service, severity, summary, status, alert_started_at) "
                        "VALUES (:id, :fingerprint, 'title', 'service', 'severity', 'summary', :status, :started_at)"
                    ),
                    {
                        "id": incident_id,
                        "fingerprint": fingerprint,
                        "status": status,
                        "started_at": started_at,
                    },
                )
