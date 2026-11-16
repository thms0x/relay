import json
from datetime import datetime

import httpx


class TempoClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    async def search_traces(
        self,
        service: str,
        start: datetime,
        end: datetime,
        limit: int = 10,
    ) -> list[dict]:
        query = f"{{ resource.service.name = {json.dumps(service)} }}"

        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{self.base_url}/api/search",
                params={
                    "q": query,
                    "start": int(start.timestamp()),
                    "end": int(end.timestamp()),
                    "limit": limit,
                },
            )
            response.raise_for_status()

        return response.json().get("traces", [])

    async def get_trace(self, trace_id: str) -> dict:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(f"{self.base_url}/api/v2/traces/{trace_id}")
            response.raise_for_status()

        return response.json()["trace"]

    async def search_error_traces(
        self,
        service: str,
        start: datetime,
        end: datetime,
        limit: int = 5,
    ) -> list[dict]:
        query = (
            f"{{ resource.service.name = {json.dumps(service)} "
            "&& (span.http.status_code >= 400 "
            "|| span.http.response.status_code >= 400 || status = error) }"
        )

        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                f"{self.base_url}/api/search",
                params={
                    "q": query,
                    "start": int(start.timestamp()),
                    "end": int(end.timestamp()),
                    "limit": limit,
                },
            )
            response.raise_for_status()

        return response.json().get("traces", [])

    async def search_traceql(
        self,
        expression: str,
        start: datetime,
        end: datetime,
        limit: int = 5,
    ) -> list[dict]:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                f"{self.base_url}/api/search",
                params={
                    "q": expression,
                    "start": int(start.timestamp()),
                    "end": int(end.timestamp()),
                    "limit": limit,
                },
            )
            response.raise_for_status()

        return response.json().get("traces", [])
