from fastapi import FastAPI

from relay.alerts.router import router as alert_router
from relay.investigations.router import router as investigation_router

app = FastAPI(title="Relay API")
app.include_router(alert_router)
app.include_router(investigation_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
