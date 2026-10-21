from .repository import InventoryRepository

class ProductNotFound(Exception):
    pass

class InsufficientStock(Exception):
    pass

class InventoryService:
    def __init__(self, repository: InventoryRepository):
        self._repository = repository

    async def get_stock(self, sku: str) -> int | None:
        quantity = await self._repository.get_stock(sku)

        if quantity is None:
            raise ProductNotFound(sku)

        return quantity
        
    async def reserve(self, sku: str, quantity: int) -> None:
        if quantity <= 0:
            raise ValueError("Quantity must be postivie.")

        success = await self._repository.reserve(
            sku=sku,
            quantity=quantity
        )

        if not success:
            if not await self._repository.product_exists(sku):
                raise ProductNotFound(sku)

            raise InsufficientStock(sku)

        
        



