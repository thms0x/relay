from datetime import datetime
from uuid import UUID, uuid4

from sentinelops.incidents.schemas import AltertManagerAltert, Incident

class IncidentService:
    def __init__(self):
        self.incidents: dict[str, Incident] = {}

    def create_incident(self, alert: AltertManagerAltert) -> Incident:
        incident = Incident(
            id=uuid4(),
            alert_fingerprint=alert.fingerprint,
            title=alert.annotations.get("title", "No title"),
            service=alert.labels.get("service", "Unknown service"),
            severity=alert.labels.get("severity", "Unknown severity"),
            summary=alert.annotations.get("summary", "No summary"),
            status="open",
            created_at=datetime.utcnow()
        )
        self.incidents[str(incident.id)] = incident
        return incident

    def get_or_create_incident(self, alert: AltertManagerAltert) -> tuple[Incident, bool]:

        for incident in self.incidents.values():
            if incident.alert_fingerprint == alert.fingerprint and incident.status != "resolved":
                return incident, False  

        new_incident = self.create_incident(alert)
        return new_incident, True

    def get_incident(self, incident_id: UUID) -> Incident | None:
        return self.incidents.get(str(incident_id))

    def list_incidents(self) -> list[Incident]:
        return list(self.incidents.values())