import os
import httpx

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from prometheus_fastapi_instrumentator import Instrumentator

from .service import CheckoutService

app = FastAPI(title="Checkout Service")

Instrumentator().instrument(app).expose(app)

checkout = CheckoutService(inventory_url=os.environ["INVENTORY_URL"])


class OrderRequest(BaseModel):
    sku: str
    quantity: int = Field(gt=0)


@app.post("/orders")
async def create_order(order: OrderRequest, request: Request):
    if order.sku == "mouse":
      raise HTTPException(
          status_code=503,
          detail="Demo regression: mouse checkout unavailable",
    )

    if (
        os.getenv("ENABLE_FAILURE_INJECTION") == "true"
        and (
            request.headers.get("x-relay-test-failure") == "true"
            or request.headers.get("x-sentinelops-test-failure") == "true"
        )
    ):
        raise HTTPException(
            status_code=503,
            detail="Simulated Checkout failure",
        )
    try:
        return await checkout.create_order(
            order.sku,
            order.quantity,
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 409:
            raise HTTPException(409, "Inventory unavailable")
        raise HTTPException(502, "Inventory Service Error")
    except (httpx.TimeoutException, httpx.RequestError):
        raise HTTPException(503, "Inventory service could not be reached")


@app.get("/health")
def health():
    return {"status": "ok"}
