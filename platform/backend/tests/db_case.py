import os
import unittest
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_alert_schemas import alert_payload

from relay.alerts.repository import AlertRepository
from relay.alerts.schemas import AltertManagerAlert
from relay.alerts.service import AlertService
from relay.models import AlertRecord, Base

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "Set TEST_DATABASE_URL to run against PostgreSQL")
class PostgreSQLCase(unittest.IsolatedAsyncioTestCase):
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

    async def deliver(
        self, status="firing", received_at=None, deployment_evidence=None, **changes
    ):
        alert = AltertManagerAlert.model_validate(alert_payload(status, **changes))
        async with self.sessions.begin() as session:
            return await AlertService(AlertRepository(session)).process_alert(
                alert, received_at, deployment_evidence
            )

    async def records(self):
        async with self.sessions() as session:
            return list((await session.scalars(select(AlertRecord))).all())

    async def events(self, alert_id):
        async with self.sessions() as session:
            return await AlertRepository(session).list_events(alert_id)
