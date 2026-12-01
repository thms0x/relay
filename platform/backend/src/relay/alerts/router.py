from datetime import datetime, timezone
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from relay.alerts.deployment import capture_demo_deployments
from relay.alerts.repository import AlertRepository
from relay.alerts.schemas import Alert, AlertEvent, AlertManagerWebhook
from relay.alerts.service import AlertService
from relay.database import get_db
from relay.investigations.automatic import automatic_investigation
from relay.investigations.service import InvestigationService

router = APIRouter()


@router.post("/webhooks/alertmanager")
async def receive_alert(
    payload: AlertManagerWebhook, session: AsyncSession = Depends(get_db)
):
    service = AlertService(AlertRepository(session))
    received_at = datetime.now(timezone.utc)
    deployment_evidence = await capture_demo_deployments(
        {
            alert.labels.get("service", "Unknown service")
            for alert in payload.alerts
            if alert.status == "firing"
        }
    )
    alerts = {}
    created = 0

    async with session.begin():
        # A consistent lock order prevents deadlocks between overlapping batches.
        ordered = sorted(
            enumerate(payload.alerts),
            key=lambda item: (item[1].fingerprint, item[1].startsAt),
        )
        for index, alert in ordered:
            saved, was_created = await service.process_alert(
                alert,
                received_at,
                deployment_evidence.get(alert.labels.get("service", "Unknown service"))
                if alert.status == "firing"
                else None,
            )
            if alert.status == "firing":
                alerts[index] = saved
                created += 1 if was_created else 0
                if was_created:
                    await InvestigationService(session).create(
                        automatic_investigation(saved, received_at),
                        uuid5(NAMESPACE_URL, f"relay:auto-investigation:{saved.id}"),
                    )

    return {
        "created": created,
        "alerts": [alerts[index] for index in sorted(alerts)],
    }


@router.get("/alerts", response_model=list[Alert])
async def list_alerts(session: AsyncSession = Depends(get_db)):
    service = AlertService(AlertRepository(session))
    return await service.list_alerts()


@router.get("/alerts/{alert_id}", response_model=Alert)
async def get_alert(alert_id: UUID, session: AsyncSession = Depends(get_db)):
    service = AlertService(AlertRepository(session))
    alert = await service.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return alert


@router.get("/alerts/{alert_id}/events", response_model=list[AlertEvent])
async def list_alert_events(alert_id: UUID, session: AsyncSession = Depends(get_db)):
    service = AlertService(AlertRepository(session))
    if await service.get_alert(alert_id) is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return await service.list_events(alert_id)
