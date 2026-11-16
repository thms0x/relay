from fastapi import FastAPI

from sentinelops.alerts.router import router as alert_router
from sentinelops.investigations.router import router as investigation_router

app = FastAPI(title="SentinelOps API")
app.include_router(alert_router)
app.include_router(investigation_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
