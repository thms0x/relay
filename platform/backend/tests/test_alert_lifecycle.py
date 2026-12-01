import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from db_case import PostgreSQLCase
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from test_alert_schemas import alert_payload

from relay.alerts.repository import AlertRepository
from relay.alerts.schemas import AltertManagerAlert
from relay.alerts.service import AlertService
from relay.models import (
    AlertEventRecord,
    Base,
    InvestigationRecord,
    InvestigationRunRecord,
)


class AlertLifecycleTests(PostgreSQLCase):
    async def test_webhook_queues_once_per_new_firing_occurrence(self):
        from relay.alerts.router import receive_alert
        from relay.alerts.schemas import AlertManagerWebhook

        observation = {"status": "observed", "deployment": {"desired_image": "image"}}

        async def send(status="firing", **changes):
            payload = AlertManagerWebhook(
                status=status, alerts=[alert_payload(status, **changes)]
            )
            async with self.sessions() as session:
                return await receive_alert(payload, session)

        with patch(
            "relay.alerts.router.capture_demo_deployments", new_callable=AsyncMock
        ) as capture:
            capture.return_value = {"checkout": observation}
            first = await send()
            await send()
            await send("resolved")
            await send(startsAt="2026-11-15T10:10:00Z")

        async with self.sessions() as session:
            cases = list(await session.scalars(select(InvestigationRecord)))
            runs = list(await session.scalars(select(InvestigationRunRecord)))
        self.assertEqual(len(cases), 2)
        self.assertEqual(len(runs), 2)
        self.assertEqual({run.number for run in runs}, {1})
        first_id = str(first["alerts"][0].id)
        first_run = next(
            run for run in runs if run.input_snapshot["alerts"][0]["id"] == first_id
        )
        self.assertEqual(first_run.status, "queued")
        self.assertEqual(
            first_run.input_snapshot["deployment_observations"][0][
                "deployment_evidence"
            ],
            observation,
        )

    async def test_resolved_before_firing_does_not_queue_investigation(self):
        from relay.alerts.router import receive_alert
        from relay.alerts.schemas import AlertManagerWebhook

        with patch(
            "relay.alerts.router.capture_demo_deployments", new_callable=AsyncMock
        ) as capture:
            capture.return_value = {}
            async with self.sessions() as session:
                await receive_alert(
                    AlertManagerWebhook(
                        status="resolved", alerts=[alert_payload("resolved")]
                    ),
                    session,
                )
            async with self.sessions() as session:
                await receive_alert(
                    AlertManagerWebhook(status="firing", alerts=[alert_payload()]),
                    session,
                )
        async with self.sessions() as session:
            self.assertEqual(list(await session.scalars(select(InvestigationRecord))), [])

    async def test_webhook_stores_one_observation_for_each_checkout_delivery(self):
        from relay.alerts.router import receive_alert
        from relay.alerts.schemas import AlertManagerWebhook

        observation = {
            "status": "observed",
            "service": "checkout",
            "observed_at": "2026-11-15T10:00:06+00:00",
            "deployment": {"desired_image": "checkout-image"},
        }
        payload = AlertManagerWebhook(
            status="firing",
            alerts=[
                alert_payload(fingerprint="checkout-one"),
                alert_payload(fingerprint="checkout-two"),
            ],
        )
        with patch(
            "relay.alerts.router.capture_demo_deployments", new_callable=AsyncMock
        ) as capture:
            capture.return_value = {"checkout": observation}
            async with self.sessions() as session:
                result = await receive_alert(payload, session)
            capture.assert_awaited_once_with({"checkout"})

        self.assertEqual(len(result["alerts"]), 2)
        for alert in result["alerts"]:
            events = await self.events(alert.id)
            self.assertEqual(events[0].deployment_evidence, observation)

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
        self.assertEqual(repeated.ended_at.isoformat(), "2026-11-15T10:05:00+00:00")
        events = await self.events(opened.id)
        self.assertEqual(
            [event.outcome for event in events],
            ["opened", "duplicate", "resolved", "duplicate"],
        )
        self.assertEqual(events[0].labels["service"], "checkout")
        self.assertEqual(events[0].annotations["summary"], "Errors increased")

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
        self.assertEqual(records[second.id].status, "firing")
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
        self.assertEqual(records[newer_id].status, "firing")
        self.assertEqual(len(await self.events(first.id)), 7)
        self.assertEqual(len(await self.events(newer_id)), 6)

    async def test_unknown_old_resolution_is_retained_without_closing_newer_alert(self):
        newer, _ = await self.deliver(startsAt="2026-11-15T10:10:00Z")
        older, _ = await self.deliver("resolved")
        self.assertNotEqual(newer.id, older.id)
        records = {record.id: record for record in await self.records()}
        self.assertEqual(records[newer.id].status, "firing")
        self.assertEqual(records[older.id].status, "resolved")

    async def test_overlapping_occurrences_resolve_independently(self):
        older, _ = await self.deliver()
        newer, _ = await self.deliver(startsAt="2026-11-15T10:10:00Z")
        await self.deliver("resolved")
        records = {record.id: record for record in await self.records()}
        self.assertEqual(records[older.id].status, "resolved")
        self.assertEqual(records[newer.id].status, "firing")

    async def test_conflicting_resolution_is_audited_without_rewriting_end(self):
        first, _ = await self.deliver("resolved")
        conflicting, _ = await self.deliver("resolved", endsAt="2026-11-15T10:06:00Z")
        self.assertEqual(first.ended_at, conflicting.ended_at)
        self.assertEqual(first.resolved_at, conflicting.resolved_at)
        event = (await self.events(first.id))[-1]
        self.assertEqual(event.outcome, "stale")
        self.assertNotEqual(event.ended_at, conflicting.ended_at)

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
            alert_id = results[0][0].id
            self.assertEqual(len({incident.id for incident, _ in results}), 1)
            records = {record.id: record for record in await self.records()}
            self.assertEqual(records[alert_id].status, "resolved")
            self.assertEqual(len(await self.events(alert_id)), 8)

    async def test_database_rejects_duplicate_occurrence_even_when_resolved(self):
        existing, _ = await self.deliver("resolved")
        async with self.sessions() as session:
            with self.assertRaises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO alerts (id, fingerprint, title, service, "
                        "severity, summary, status, created_at, started_at, ended_at, "
                        "resolved_at, first_received_at, last_received_at, labels, annotations) "
                        "SELECT :new_id, fingerprint, title, service, "
                        "severity, summary, status, created_at, started_at, ended_at, "
                        "resolved_at, first_received_at, last_received_at, labels, annotations "
                        "FROM alerts WHERE id = :existing_id"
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
        from relay.alerts.router import router
        from relay.database import get_db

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
            self.assertEqual(len(response.json()["alerts"]), 2)
            alert_id = response.json()["alerts"][0]["id"]
            events = await client.get(f"/alerts/{alert_id}/events")
            self.assertEqual(events.status_code, 200)
            self.assertEqual(len(events.json()), 2)
            missing = await client.get(f"/alerts/{uuid4()}/events")
            self.assertEqual(missing.status_code, 404)
            resolved = await client.post(
                "/webhooks/alertmanager",
                json={"status": "resolved", "alerts": [alert_payload("resolved")]},
            )
            self.assertEqual(resolved.json(), {"created": 0, "alerts": []})

    async def test_concurrent_reverse_order_batches_do_not_deadlock(self):
        from relay.alerts.router import receive_alert
        from relay.alerts.schemas import AlertManagerWebhook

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
                    [incident.fingerprint for incident in result["alerts"]],
                    fingerprints,
                )
                return result

        results = await asyncio.wait_for(
            asyncio.gather(batch(["a", "b"]), batch(["b", "a"])), 20
        )
        self.assertEqual(sum(result["created"] for result in results), 2)
        self.assertEqual(len(await self.records()), 2)
        async with self.sessions() as session:
            self.assertEqual(
                len(list(await session.scalars(select(InvestigationRecord)))), 2
            )
            self.assertEqual(
                len(list(await session.scalars(select(InvestigationRunRecord)))), 2
            )

    async def test_incident_and_event_are_rolled_back_together(self):
        async with self.sessions() as session:
            async with session.begin():
                await AlertService(AlertRepository(session)).process_alert(
                    AltertManagerAlert.model_validate(alert_payload())
                )
                await session.rollback()
        self.assertEqual(await self.records(), [])
        async with self.sessions() as session:
            self.assertEqual(list(await session.scalars(select(AlertEventRecord))), [])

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
            self.assertIsNone(record.ended_at)
        legacy = next(record for record in records if record.started_at is None)
        resolved, _ = await self.deliver("resolved")
        newer, _ = await self.deliver(startsAt="2026-11-15T10:10:00Z")
        await self.deliver("resolved")
        records = {record.id: record for record in await self.records()}
        self.assertEqual(records[legacy.id].status, "firing")
        self.assertEqual(records[resolved.id].status, "resolved")
        self.assertEqual(records[newer.id].status, "firing")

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
        return "\n".join(
            (Path(__file__).parents[1] / "migrations" / name).read_text()
            for name in (
                "001_alert_occurrences.sql",
                "002_investigations.sql",
                "003_alert_deployment_evidence.sql",
            )
        )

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
