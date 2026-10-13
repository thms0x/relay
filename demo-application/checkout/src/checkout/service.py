import httpx

class CheckoutService: 
    def __init__(self, inventory_url: str):
        self.__inventory_url = inventory_url

    async def create_order(self, sku: str, quantity: int) -> dict:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"{self.__inventory_url}/reserve", 
                json = {
                    "sku": sku, 
                    "quantity": quantity,
                },
            )
            response.raise_for_status()

            return {
                "status": "confirmed",
                "sku": "sku",
                "quantity": "quantity"
            }