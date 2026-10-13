from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .service import InventoryService

app = FastAPI(title="Inventory Service")

inventory = InventoryService()

class ReserveRequest(BaseModel):
    sku: str
    quantity: int = Field(gt=0)

@app.get("/stock/{sku}")
def get_stock(sku: str):
    quantity = inventory.get_stock(sku)

    if quantity is None:
        raise HTTPException(404, "Product not found")

    return {"sku": sku, "aivalable": quantity}

@app.post("/reserve")
def reserve(request: ReserveRequest):
    success = inventory.reserve(
        request.sku,
        request.quantity,
    )

    if not success:
        raise HTTPException(409, "Not enough quantity or product not found")

    return {"status": "reserved"}

@app.get("/health")
def get_health():
    return {
        "status": "ok"
    }