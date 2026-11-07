from datetime import datetime
from uuid import uuid4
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