from fastapi import FastAPI

from sentinelops.incidents.router import router as incident_router

app = FastAPI(title="SentinelOps API")
app.include_router(incident_router)

@app.get("/health")
async def health():
    return {"status": "ok"}