from fastapi import APIRouter, HTTPException
from uuid import UUID

from sentinelops.incidents.schemas import AlertManagerWebhook, Incident
from sentinelops.incidents.service import IncidentService

router = APIRouter()

incident_service = IncidentService()

@router.post("/webhooks/alertmanager")
async def receive_alert(payload: AlertManagerWebhook):
    incidents = []
    created = 0

    for alert in payload.alerts:
        if(alert.status != "firing"):
            continue

        incident, was_created = incident_service.get_or_create_incident(alert)
        incidents.append(incident)

        if was_created:
            created += 1


    return{
        "created": created,
        "incidents": incidents
    }

@router.get("/incidents", response_model=list[Incident])
async def list_incidents():
    return incident_service.list_incidents()

@router.get("/incidents/{incident_id}", response_model=Incident)
async def get_incident(incident_id: UUID):
    incident = incident_service.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident
