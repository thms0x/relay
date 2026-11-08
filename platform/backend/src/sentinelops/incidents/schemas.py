from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field



# one alert
class AltertManagerAltert(BaseModel):
    status: str
    fingerprint: str
    labels: dict[str, str]
    annotations: dict[str, str] = Field(default_factory=dict)

# outer webhook, multiple alerts
class AlertManagerWebhook(BaseModel):
    status: str
    alerts: list[AltertManagerAltert]

class Incident(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: UUID
    alert_fingerprint: str
    title: str
    service: str 
    severity: str
    summary: str
    status: str
    created_at: datetime
    