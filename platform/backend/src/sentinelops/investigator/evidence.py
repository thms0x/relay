import json
from datetime import datetime

from sentinelops.investigator.prometheus import PrometheusClient


async def collect_baseline(
    prometheus: PrometheusClient,
    service: str,
    start: datetime,
    end: datetime,
    store,
) -> dict:
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("Observation window must have a timezone")

    selector = f"job={json.dumps(service)}"

    queries = {
        "request_rate": (f"sum(rate(http_requests_total{{{selector}}}[2m]))"),
        "error_5xx_rate": (
            "sum(rate(http_requests_total{"
            f'{selector},status="5xx"'
            "}[2m])) or vector(0)"
        ),
        "p95_latency_seconds": (
            "histogram_quantile(0.95, "
            "sum by (le) (rate("
            f"http_request_duration_seconds_bucket{{{selector}}}[5m]"
            ")))"
        ),
    }

    metrics = {}

    for name, expression in queries.items():
        result = await store.capture(
            "prometheus",
            name,
            {
                "service": service,
                "query": expression,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "step": "30s",
            },
            lambda: prometheus.range_query(
                expression=expression, start=start, end=end, step="30s"
            ),
        )

        metrics[name] = {
            "query": expression,
            "series": result,
        }

    return {
        "service": service,
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "metrics": metrics,
    }
