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

    async def label_names(self, selector: str | None = None) -> list[str]:
        params = {"match[]": selector} if selector else {}

        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=10.0,
        ) as client:
            response = await client.get("/api/v1/labels", params=params)
            response.raise_for_status()

            payload = response.json()

            if payload["status"] != "success":
                raise ValueError(f"Label discovery failed: {payload}")

            return payload["data"]


    async def label_values(
        self,
        label: str,
        selector: str | None = None,
    ) -> list[str]:
        params = {"match[]": selector} if selector else {}

        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=10.0,
        ) as client:
            response = await client.get(
                f"/api/v1/label/{label}/values",
                params=params,
            )
            response.raise_for_status()

            payload = response.json()

            if payload["status"] != "success":
                raise ValueError(f"Label discovery failed: {payload}")

            return payload["data"]

    async def get_alert_rule(self, alert_name: str) -> dict | None:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{self.base_url.rstrip('/')}/api/v1/rules",
                params={
                    "type": "alert",
                    "rule_name[]": alert_name,
                },
            )
            response.raise_for_status()
            payload = response.json()

        if payload.get("status") != "success":
            raise ValueError("Prometheus rule lookup failed")

        matches = []

        for group in payload["data"]["groups"]:
            for rule in group["rules"]:
                if (
                    rule.get("type") == "alerting"
                    and rule.get("name") == alert_name
                ):
                    matches.append({
                        "name": rule["name"],
                        "expression": rule["query"],
                        "labels": rule.get("labels", {}),
                        "for_seconds": rule.get("duration"),
                        "group": group["name"],
                    })

        # Don't guess if multiple rules have the same name.
        return matches[0] if len(matches) == 1 else None