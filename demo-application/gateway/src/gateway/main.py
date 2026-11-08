import os 
import httpx

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from prometheus_fastapi_instrumentator import Instrumentator

from .clients import CheckoutClient

app = FastAPI(title="API Gateway")

Instrumentator().instrument(app).expose(app)

checkout_client = CheckoutClient(
    os.environ["CHECKOUT_URL"]
)

class OrderRequest(BaseModel):
    sku: str 
    quantity: int = Field(gt=0)

@app.post("/checkout")
async def checkout(order: OrderRequest):
    try:
        return await checkout_client.create_order(
            order.model_dump()
        )
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code,
            detail="Checkout request failed"
        )
    except (httpx.TimeoutException, httpx.RequestError):
        raise HTTPException(503, "Checkout service unavailable")

@app.get("/health")
def health():
    return {"status": "ok"}