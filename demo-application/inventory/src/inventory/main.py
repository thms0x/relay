from collections.abc import AsyncIterator
from curses.ascii import HT

from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
from prometheus_fastapi_instrumentator import Instrumentator

from .database import get_db
from .repository import InventoryRepository
from .service import (InventoryService, ProductNotFound, InsufficientStock)

app = FastAPI(title="Inventory Service")
Instrumentator().instrument(app).expose(app)

def get_inventory_service(session: AsyncSession = Depends(get_db),) -> InventoryService:
    repository = InventoryRepository(session)
    return InventoryService(repository)

class ReserveRequest(BaseModel):
    sku: str
    quantity: int = Field(gt=0)

class StockResponse(BaseModel):
    sku: str
    available: int | None

@app.get("/stock/{sku}")
async def get_stock(sku: str, service: InventoryService = Depends(get_inventory_service)):
    try:
        quantity = await service.get_stock(sku)

    except ProductNotFound:
        raise HTTPException(
            status_code=404,
            detail = "Product not found"
        )

    return StockResponse(sku=sku, available=quantity)

@app.post("/reserve")
async def reserve(request: ReserveRequest, service: InventoryService = Depends(get_inventory_service), session: AsyncSession = Depends(get_db)):
    try:
        async with session.begin():
            await service.reserve(
                sku = request.sku,
                quantity=request.quantity
            )
    except ProductNotFound:
        raise HTTPException(
            status_code=404,
            detail="Product not found"
        )

    except InsufficientStock:
        raise HTTPException(
            status_code=409,
            detail="Insufficient stock."
        )

    return {"status": "reserved"}


@app.get("/health")
async def get_health():
    return {
        "status": "ok"
    }