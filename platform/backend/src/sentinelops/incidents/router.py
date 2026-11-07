from fastapi import APIRouter

from sentinelops.incidents.schemas import AlertManagerWebhook, Incident
from sentinelops.incidents.service import IncidentService

router = APIRouter()

incident_service = IncidentService()

@router.post("/webhooks/alertmanager")
async def receive_alert(payload: AlertManagerWebhook):
    created_incidents = []

    for alert in payload.alerts:
        incident = incident_service.create_incident(alert)
        created_incidents.append(incident)
    return{
        "created": len(created_incidents),
        "incidents": created_incidents
    }