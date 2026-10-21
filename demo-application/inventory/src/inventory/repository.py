from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Stock, Product


class InventoryRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_stock(self, sku: str) -> int | None:
        statement = select(Stock.quantity).where(Stock.sku == sku)

        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def product_exists(self, sku: str) -> bool:
        statement = select(Product.sku).where(Product.sku == sku)
        result = await self.session.execute(statement)
        return result.scalar_one_or_none() is not None

    async def reserve(self, sku: str, quantity: int) -> bool:
        statement = (
            update(Stock)
            .where(Stock.sku == sku, Stock.quantity >= quantity)
            .values(quantity=(Stock.quantity - quantity))
            .returning(Stock.sku)
        )

        result = await self.session.execute(statement)
        return result.scalar_one_or_none() is not None

