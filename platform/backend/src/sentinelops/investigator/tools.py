import re
import json

from langchain_core.tools import tool

from sentinelops.investigator.prometheus import PrometheusClient

def get_prometheus() -> PrometheusClient:
    import os

    return PrometheusClient(base_url=os.getenv("PROMETHEUS_URL", "http://localhost:9090"))

@tool
async def discover_metrics(prefix: str = "") -> str:
    """Discover available Prometheus metric names, optionally filtered by prefix."""
    names = await get_prometheus().metric_names()
    matches = [name for name in names if name.startswith(prefix)]

    return json.dumps(matches[:100])


@tool
async def discover_label_values(label: str, metric: str) -> str:
    """Discover observed label values for a Prometheus metric."""
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", label):
        return json.dumps({"error": "Invalid label name"})

    if not re.fullmatch(r"[a-zA-Z_:][a-zA-Z0-9_:]*", metric):
        return json.dumps({"error": "Invalid metric name"})

    values = await get_prometheus().label_values(label, metric)

    return json.dumps(values[:100])


@tool
async def query_prometheus(expression: str) -> str:
    """Execute a read-only instant PromQL query."""
    if len(expression) > 500:
        return json.dumps({"error": "PromQL expression too long"})

    result = await get_prometheus().instant_query(expression)

    return json.dumps(result[:20])