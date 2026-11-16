from datetime import datetime

from relay.investigator.tempo import TempoClient


def extract_attributes(attributes: list[dict]) -> dict:
    return {
        item["key"]: next(iter(item["value"].values()), None) for item in attributes
    }


async def collect_trace_evidence(
    tempo: TempoClient,
    service: str,
    start: datetime,
    end: datetime,
    store,
) -> dict:
    matches = await store.capture(
        "tempo",
        "search_error_traces",
        {
            "service": service,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "limit": 5,
        },
        lambda: tempo.search_error_traces(
            service=service, start=start, end=end, limit=5
        ),
    )

    error_matches = len(matches)
    search_scope = "error_traces"
    if not matches:
        search_scope = "service_traces"
        matches = await store.capture(
            "tempo",
            "search_traces",
            {
                "service": service,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "limit": 5,
            },
            lambda: tempo.search_traces(service=service, start=start, end=end, limit=5),
        )

    evidence = {
        "service": service,
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "search_scope": search_scope,
        "error_filter": "HTTP 4xx/5xx or span error status",
        "matching_error_traces": error_matches,
        "matching_traces": len(matches),
        "search_limit": 5,
        "traces": [],
    }

    for match in matches[:3]:
        trace_id = match["traceID"]
        trace = await store.capture(
            "tempo",
            "get_trace",
            {"trace_id": trace_id},
            lambda: tempo.get_trace(trace_id),
        )

        spans = []

        for resource_span in trace.get("resourceSpans", []):
            resource_attrs = extract_attributes(
                resource_span.get("resource", {}).get("attributes", [])
            )

            span_service = resource_attrs.get("service.name")

            for scope in resource_span.get("scopeSpans", []):
                for span in scope.get("spans", []):
                    name = span.get("name", "")

                    # Ignore low-level ASGI send/receive spans.
                    if name.endswith((" http send", " http receive")):
                        continue

                    attrs = extract_attributes(span.get("attributes", []))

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
                            event_attrs = extract_attributes(
                                event.get("attributes", [])
                            )
                            exceptions.append(
                                {
                                    "type": event_attrs.get("exception.type"),
                                    "message": str(
                                        event_attrs.get("exception.message", "")
                                    )[:200],
                                }
                            )

                    spans.append(
                        {
                            "service": span_service,
                            "name": name,
                            "span_id": span.get("spanId"),
                            "parent_span_id": span.get("parentSpanId"),
                            "duration_ms": duration_ms,
                            "http_status": attrs.get(
                                "http.response.status_code",
                                attrs.get("http.status_code"),
                            ),
                            "method": attrs.get(
                                "http.request.method", attrs.get("http.method")
                            ),
                            "route": attrs.get("http.route"),
                            "status": span.get("status", {}),
                            "exceptions": exceptions,
                        }
                    )

        evidence["traces"].append(
            {
                "trace_id": trace_id,
                "spans": spans[:25],
            }
        )

    return evidence
