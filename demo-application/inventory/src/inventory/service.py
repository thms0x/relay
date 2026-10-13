from threading import Lock

class InventoryService:
    def __init__(self):
        self._stock = {
            "keyboard": 20,
            "mouse": 10,
        }
        self._lock = Lock()

    def get_stock(self, sku: str) -> int | None:
        with self._lock:
            return self._stock.get(sku)

    def reserve(self, sku: str, quantity: int) -> bool:
        with self._lock:
            available = self._stock.get(sku, 0)

            if quantity <= 0 or available < quantity:
                return False

            self._stock[sku] -= quantity
            return True



