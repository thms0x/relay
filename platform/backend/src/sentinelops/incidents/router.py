from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from sentinelops.database import get_db
from sentinelops.incidents.schemas import AlertManagerWebhook, Incident
from sentinelops.incidents.repository import IncidentRepository
from sentinelops.incidents.service import IncidentService

from sentinelops.investigator.service import investigate_incident

router = APIRouter()


@router.post("/webhooks/alertmanager")
async def receive_alert(payload: AlertManagerWebhook, session: AsyncSession = Depends(get_db)):
    service = IncidentService(IncidentRepository(session))
    incidents = []
    created = 0

    async with session.begin():
        for alert in payload.alerts:
            if alert.status == "firing":
                incident, was_created = await service.get_or_create_incident(alert)
                incidents.append(incident)
                created += 1 if was_created else 0

            elif alert.status == "resolved":
                resolved_incident = await service.resolve_incident(alert.fingerprint)

    return{
        "created": created,
        "incidents": incidents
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