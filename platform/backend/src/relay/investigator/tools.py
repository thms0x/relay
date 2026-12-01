import json
import re
from datetime import datetime, timezone

import httpx
from langchain_core.tools import tool

from relay.investigator.flux import FluxClient
from relay.investigator.ghcr import GHCRClient, ImageMetadataError
from relay.investigator.git import GitHubGitClient, GitInspectionError
from relay.investigator.prometheus import PrometheusClient
from relay.investigator.release import (
    REPOSITORIES,
    GitHubManifestClient,
    ReleaseLookupError,
    historical_release_window,
    recent_applied_images,
)
from relay.investigator.tempo import TempoClient


def get_prometheus() -> PrometheusClient:
    import os

    return PrometheusClient(
        base_url=os.getenv("PROMETHEUS_URL", "http://localhost:9090")
    )


@tool
async def get_demo_flux_status() -> str:
    """Read the current Flux release status for the relay-demo deployment."""
    try:
        status = await FluxClient().get_demo_status()
    except (httpx.HTTPError, OSError, ValueError) as exc:
        return json.dumps(
            {
                "error": "Flux status unavailable",
                "error_type": type(exc).__name__,
            }
        )

    return json.dumps(status)


@tool
async def get_demo_applied_manifest_image(service: str) -> str:
    """Find a demo service's pinned image in the Git revision Flux last applied.

    Supports gateway, checkout, and inventory. This is the manifest selection
    observed now, not proof of the image running at the alert time.
    """
    if service not in REPOSITORIES:
        return json.dumps(
            {"error": "Applied manifest image unavailable", "error_type": "UnknownService"}
        )

    try:
        status = await FluxClient().get_demo_status()
        result = await GitHubManifestClient().image_at_revision(
            service, status.get("last_applied_revision")
        )
    except (httpx.HTTPError, OSError, ValueError) as exc:
        return json.dumps(
            {
                "error": "Applied manifest image unavailable",
                "error_type": type(exc).__name__,
            }
        )

    return json.dumps(
        {
            **result,
            "flux_observed_at": status["observed_at"],
            "flux_source_revision": status.get("source_revision"),
        }
    )


@tool
async def get_demo_recent_applied_images(service: str) -> str:
    """Find current and recent demo image pins from successful Flux history.

    Supports gateway, checkout, and inventory. Earlier entries are comparison
    candidates, not verified healthy releases or proof of Pods at alert time.
    """
    if service not in REPOSITORIES:
        return json.dumps(
            {"error": "Recent applied images unavailable", "error_type": "UnknownService"}
        )

    try:
        status = await FluxClient().get_demo_status()
        result = await recent_applied_images(
            service, status, GitHubManifestClient()
        )
    except (httpx.HTTPError, OSError, ValueError) as exc:
        return json.dumps(
            {
                "error": "Recent applied images unavailable",
                "error_type": type(exc).__name__,
            }
        )

    return json.dumps(result)


@tool
async def get_demo_image_source_revision(service: str, digest: str) -> str:
    """Read a demo image's source revision label by its observed sha256 digest.

    Only use a digest obtained from release evidence. Supports gateway, checkout,
    and inventory images published under ghcr.io/thms0x.
    """
    try:
        result = await GHCRClient().source_revision(service, digest)
    except (httpx.HTTPError, ImageMetadataError, ValueError) as exc:
        return json.dumps(
            {
                "error": "Image source revision unavailable",
                "error_type": type(exc).__name__,
            }
        )

    return json.dumps(result)


@tool
async def compare_demo_release_source(
    service: str, previous_digest: str, current_digest: str
) -> str:
    """Compare Git code between two observed demo image digests.

    Use a prior candidate digest and current digest from the recent applied
    images tool. The comparison is limited to this service's source and
    Kubernetes manifest. Image revision labels remain build claims.
    """
    try:
        registry = GHCRClient()
        previous = await registry.source_revision(service, previous_digest)
        current = await registry.source_revision(service, current_digest)
        result = await GitHubGitClient().compare(
            service,
            previous["source_revision_label"],
            current["source_revision_label"],
        )
    except (httpx.HTTPError, ImageMetadataError, GitInspectionError, ValueError) as exc:
        return json.dumps(
            {
                "error": "Demo release source comparison unavailable",
                "error_type": type(exc).__name__,
            }
        )

    return json.dumps(
        {
            **result,
            "previous_image": previous["image"],
            "current_image": current["image"],
        }
    )


@tool
async def inspect_demo_source_commit(service: str, source_revision: str) -> str:
    """Inspect one commit returned by the demo release source comparison.

    Returns only the affected service's code and Kubernetes manifest changes.
    Use this to attribute relevant changes when a release spans several commits.
    """
    try:
        result = await GitHubGitClient().inspect_commit(service, source_revision)
    except (httpx.HTTPError, GitInspectionError, ValueError) as exc:
        return json.dumps(
            {
                "error": "Demo source commit unavailable",
                "error_type": type(exc).__name__,
            }
        )
    return json.dumps(result)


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


def make_instant_query_tool(at: datetime):
    @tool
    async def query_prometheus(expression: str) -> str:
        """Execute an instant PromQL query at the investigation window end."""
        if len(expression) > 500:
            return json.dumps({"error": "PromQL expression too long"})
        result = await get_prometheus().instant_query(expression, at=at)
        return json.dumps(result[:20])

    return query_prometheus


def make_window_query_tool(start: datetime, end: datetime):

    @tool
    async def query_incident_metrics(expression: str) -> str:
        """Execute a historical PromQL range query around the incident.
        Use this for additional incident evidence, not current metrics.
        The time window is provided automatically.
        The expression must return an instant vector or scalar. Wrap range
        selectors in functions, such as min_over_time(up[30m]); do not submit
        a bare range selector such as up[30m].
        """
        if len(expression) > 500:
            return json.dumps({"error": "Query too long"})

        results = await get_prometheus().range_query(
            expression=expression,
            start=start,
            end=end,
            step="30s",
        )

        return json.dumps(
            {
                "query": expression,
                "window_start": start.isoformat(),
                "window_end": end.isoformat(),
                "series": _metric_series(results),
            }
        )

    return query_incident_metrics


def _metric_series(results: list[dict]) -> list[dict]:
    return [
        {
            "metric": item["metric"],
            "samples": [
                {
                    "time_utc": datetime.fromtimestamp(
                        float(timestamp), tz=timezone.utc
                    ).isoformat(),
                    "value": value,
                }
                for timestamp, value in item["values"][:25]
            ],
        }
        for item in results[:10]
    ]


@tool
async def query_historical_release_metrics(
    service: str, applied_revision: str, expression: str
) -> str:
    """Query Prometheus around a prior successful Flux revision.

    The revision must appear in recent successful Flux history. The tool chooses
    a bounded window after that revision's first reconciliation. Use service-
    scoped PromQL with up to a five-minute lookback, and check request volume
    before calling a release healthy.
    """
    if not expression.strip() or len(expression) > 500:
        return json.dumps({"error": "Invalid PromQL expression"})
    try:
        status = await FluxClient().get_demo_status()
        window = historical_release_window(service, applied_revision, status)
    except ReleaseLookupError as exc:
        return json.dumps(
            {"error": "Historical release window unavailable", "reason": str(exc)}
        )
    except (httpx.HTTPError, OSError) as exc:
        return json.dumps(
            {
                "error": "Historical release window unavailable",
                "error_type": type(exc).__name__,
            }
        )

    results = await get_prometheus().range_query(
        expression=expression,
        start=window["window_start"],
        end=window["window_end"],
        step="90s",
    )
    return json.dumps(
        {
            **window,
            "window_start": window["window_start"].isoformat(),
            "window_end": window["window_end"].isoformat(),
            "query": expression,
            "series": _metric_series(results),
        }
    )


def make_tempo_tools(tempo: TempoClient, start: datetime, end: datetime):
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("Investigation window must be timezone-aware")

    # Private to this investigation; prevents arbitrary trace-ID lookups.
    allowed_trace_ids: set[str] = set()

    def attributes_as_dict(items: list[dict]) -> dict:
        return {
            item["key"]: next(iter(item.get("value", {}).values()), None)
            for item in items
        }

    @tool
    async def search_incident_traces(traceql: str) -> str:
        """Search Tempo using TraceQL during the incident window.

        Use this to find failed requests, slow spans, and relevant
        service operations. Returns trace IDs for further inspection.
        """
        if not traceql.strip() or len(traceql) > 500:
            return json.dumps({"error": "Invalid TraceQL expression"})

        try:
            results = await tempo.search_traceql(
                expression=traceql,
                start=start,
                end=end,
                limit=5,
            )
        except httpx.HTTPError as exc:
            return json.dumps(
                {
                    "error": "Tempo search failed",
                    "error_type": type(exc).__name__,
                }
            )

        traces = []

        for item in results[:5]:
            trace_id = item.get("traceID")
            if not trace_id:
                continue

            allowed_trace_ids.add(trace_id.lower())

            traces.append(
                {
                    "trace_id": trace_id,
                    "root_service": item.get("rootServiceName"),
                    "root_name": item.get("rootTraceName"),
                    "duration_ms": item.get("durationMs"),
                }
            )

        return json.dumps(
            {
                "query": traceql,
                "window_start": start.isoformat(),
                "window_end": end.isoformat(),
                "traces": traces,
            }
        )

    @tool
    async def search_historical_release_traces(
        service: str, applied_revision: str
    ) -> str:
        """Find error and general service traces during an earlier Flux release.

        Only revisions in recent successful Flux history are accepted. Returned
        trace IDs can be inspected with inspect_incident_trace.
        """
        try:
            status = await FluxClient().get_demo_status()
            window = historical_release_window(service, applied_revision, status)
        except ReleaseLookupError as exc:
            return json.dumps(
                {"error": "Historical release window unavailable", "reason": str(exc)}
            )
        except (httpx.HTTPError, OSError) as exc:
            return json.dumps(
                {
                    "error": "Historical release window unavailable",
                    "error_type": type(exc).__name__,
                }
            )

        try:
            errors = await tempo.search_error_traces(
                service, window["window_start"], window["window_end"], limit=5
            )
            samples = await tempo.search_traces(
                service, window["window_start"], window["window_end"], limit=5
            )
        except httpx.HTTPError as exc:
            return json.dumps(
                {
                    "error": "Historical Tempo search failed",
                    "error_type": type(exc).__name__,
                }
            )

        def summarize(items: list[dict]) -> list[dict]:
            found = []
            for item in items[:5]:
                trace_id = item.get("traceID")
                if not isinstance(trace_id, str) or not re.fullmatch(
                    r"[0-9a-fA-F]{32}", trace_id
                ):
                    continue
                allowed_trace_ids.add(trace_id.lower())
                found.append(
                    {
                        "trace_id": trace_id,
                        "root_service": item.get("rootServiceName"),
                        "root_name": item.get("rootTraceName"),
                        "duration_ms": item.get("durationMs"),
                    }
                )
            return found

        return json.dumps(
            {
                **window,
                "window_start": window["window_start"].isoformat(),
                "window_end": window["window_end"].isoformat(),
                "error_traces": summarize(errors),
                "service_traces": summarize(samples),
                "trace_search_limit_per_scope": 5,
            }
        )

    @tool
    async def inspect_incident_trace(trace_id: str) -> str:
        """Inspect a trace found by incident or historical release search.

        Returns service names, operations, HTTP statuses, durations,
        parent span IDs, and recorded exceptions.
        """
        if not re.fullmatch(r"[0-9a-fA-F]{32}", trace_id):
            return json.dumps({"error": "Invalid trace ID"})

        if trace_id.lower() not in allowed_trace_ids:
            return json.dumps({"error": "Search for this trace before inspecting it"})

        try:
            trace = await tempo.get_trace(trace_id)
        except httpx.HTTPError as exc:
            return json.dumps(
                {
                    "error": "Trace retrieval failed",
                    "error_type": type(exc).__name__,
                }
            )

        spans = []

        for resource_span in trace.get("resourceSpans", []):
            resource_attrs = attributes_as_dict(
                resource_span.get("resource", {}).get("attributes", [])
            )
            service = resource_attrs.get("service.name")

            for scope in resource_span.get("scopeSpans", []):
                for span in scope.get("spans", []):
                    name = span.get("name", "")

                    if name.endswith((" http send", " http receive")):
                        continue

                    attrs = attributes_as_dict(span.get("attributes", []))

                    start_ns = int(span.get("startTimeUnixNano", 0))
                    end_ns = int(span.get("endTimeUnixNano", 0))

                    duration_ms = (
                        round((end_ns - start_ns) / 1_000_000, 2)
                        if start_ns and end_ns
                        else None
                    )

                    exceptions = []

                    for event in span.get("events", []):
                        if event.get("name") == "exception":
                            event_attrs = attributes_as_dict(
                                event.get("attributes", [])
                            )
                            exceptions.append(
                                {
                                    "type": event_attrs.get("exception.type"),
                                    "message": str(
                                        event_attrs.get("exception.message", "")
                                    )[:160],
                                }
                            )

                    spans.append(
                        {
                            "service": service,
                            "name": name,
                            "span_id": span.get("spanId"),
                            "parent_span_id": span.get("parentSpanId"),
                            "duration_ms": duration_ms,
                            "http_status": (
                                attrs.get("http.status_code")
                                or attrs.get("http.response.status_code")
                            ),
                            "method": (
                                attrs.get("http.method")
                                or attrs.get("http.request.method")
                            ),
                            "route": attrs.get("http.route"),
                            "span_status": span.get("status", {}),
                            "exceptions": exceptions[:3],
                        }
                    )

        return json.dumps(
            {
                "trace_id": trace_id,
                "total_spans": len(spans),
                "truncated": len(spans) > 25,
                "spans": spans[:25],
            }
        )

    return [
        search_incident_traces,
        search_historical_release_traces,
        inspect_incident_trace,
    ]
