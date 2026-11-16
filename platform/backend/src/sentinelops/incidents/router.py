from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from sentinelops.database import get_db
from sentinelops.incidents.repository import IncidentRepository
from sentinelops.incidents.schemas import AlertManagerWebhook, Incident, IncidentEvent
from sentinelops.incidents.service import IncidentService
from sentinelops.investigator.service import investigate_incident

router = APIRouter()


@router.post("/webhooks/alertmanager")
async def receive_alert(
    payload: AlertManagerWebhook, session: AsyncSession = Depends(get_db)
):
    service = IncidentService(IncidentRepository(session))
    received_at = datetime.now(timezone.utc)
    incidents = {}
    created = 0

    async with session.begin():
        # A consistent lock order prevents deadlocks between overlapping batches.
        alerts = sorted(
            enumerate(payload.alerts),
            key=lambda item: (item[1].fingerprint, item[1].startsAt),
        )
        for index, alert in alerts:
            incident, was_created = await service.process_alert(alert, received_at)
            if alert.status == "firing":
                incidents[index] = incident
                created += 1 if was_created else 0

    return {
        "created": created,
        "incidents": [incidents[index] for index in sorted(incidents)],
    }


@router.get("/incidents", response_model=list[Incident])
async def list_incidents(session: AsyncSession = Depends(get_db)):
    service = IncidentService(IncidentRepository(session))
    return await service.list_incidents()


@router.get("/incidents/{incident_id}", response_model=Incident)
async def get_incident(incident_id: UUID, session: AsyncSession = Depends(get_db)):
    service = IncidentService(IncidentRepository(session))
    incident = await service.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


@router.post("/incidents/{incident_id}/investigate")
async def investigate(
    incident_id: UUID,
    session: AsyncSession = Depends(get_db),
):
    service = IncidentService(IncidentRepository(session))

    async with session.begin():
        incident = await service.get_incident(incident_id)

    if incident is None:
        raise HTTPException(
            status_code=404,
            detail="Incident not found",
        )

    return await investigate_incident(incident)


@router.get("/incidents/{incident_id}/events", response_model=list[IncidentEvent])
async def list_incident_events(
    incident_id: UUID, session: AsyncSession = Depends(get_db)
):
    service = IncidentService(IncidentRepository(session))
    if await service.get_incident(incident_id) is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return await service.list_events(incident_id)
