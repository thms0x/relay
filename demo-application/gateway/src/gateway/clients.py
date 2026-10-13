import re

import httpx

class CheckoutClient:
    def __init__(self, base_url: str):
        self.__base_url = base_url

    async def create_order(self, order: dict) -> dict:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                f"{self.__base_url}/orders",
                json=order
            )

        response.raise_for_status()
        return response.json()