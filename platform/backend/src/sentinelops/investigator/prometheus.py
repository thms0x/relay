from datetime import datetime

import httpx

class PrometheusClient:
    def __init__(self, base_url: str):
        self.base_url = base_url

    async def instant_query(self, expression: str, at: datetime | None = None) -> list[dict]:
        params = {"query": expression}

        if at is not None:
            params["time"] = at.isoformat()

        async with httpx.AsyncClient(base_url=self.base_url, timeout=5.0) as client:
            response = await client.get("/api/v1/query", params=params)
            response.raise_for_status()

            payload = response.json()

            if payload["status"] != "success": 
                raise ValueError(f"Prometheus query failed: {payload}")

            return payload["data"]["result"]

    async def range_query(self, expression: str, start: datetime, end: datetime, step: str = "15s") -> list[dict]:
        params = {
            "query": expression,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "step": step
        }

        async with httpx.AsyncClient(base_url=self.base_url, timeout=10.0) as client:
            response = await client.get("/api/v1/query_range", params=params)
            response.raise_for_status()

            payload = response.json()

            if payload["status"] != "success":
                raise ValueError(f"Prometheus range query failed: {payload}")

            return payload["data"]["result"]

    async def metric_names(self) -> list[str]:
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=10.0,
        ) as client:
            response = await client.get(
                "/api/v1/label/__name__/values"
            )
            response.raise_for_status()

            payload = response.json()

            if payload["status"] != "success":
                raise ValueError(
                    f"Metric discovery failed: {payload}"
                )

            return payload["data"]
