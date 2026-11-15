import json
import os
from datetime import datetime, timezone
import httpx

from langchain_core.messages import HumanMessage

from sentinelops.incidents.schemas import Incident
from sentinelops.investigator.agent import build_agent
from sentinelops.investigator.evidence import collect_baseline
from sentinelops.investigator.prometheus import PrometheusClient
from sentinelops.investigator.tempo import TempoClient
from sentinelops.investigator.trace_evidence import collect_trace_evidence


async def investigate_incident(incident: Incident) -> dict:
    prometheus = PrometheusClient(os.environ["PROMETHEUS_URL"])

    incident_time = incident.created_at

    alert_name = (incident.alert_labels or {}).get("alertname")
    alert_rule = None

    if alert_name:
        try:
            alert_rule = await prometheus.get_alert_rule(alert_name)
        except (httpx.HTTPError, ValueError):
            alert_rule = None

    # Older incidents may contain naive UTC timestamps.
    if incident_time.tzinfo is None:
        incident_time = incident_time.replace(tzinfo=timezone.utc)

    baseline = await collect_baseline(
        prometheus=prometheus,
        service=incident.service,
        incident_time=incident_time,
    )

    agent = build_agent(incident_time)

    baseline_summary = {}

    for name, data in baseline["metrics"].items():
        samples = [
            sample
            for series in data["series"]
            for sample in series["values"]
        ]

        baseline_summary[name] = {
            "query": data["query"],
            "recent_samples": [
                {
                    "time_utc": datetime.fromtimestamp(
                        float(timestamp), tz=timezone.utc
                    ).isoformat(),
                    "value": float(value),
                }
                for timestamp, value in samples[-3:]
            ],
        }

    tempo = TempoClient(os.environ["TEMPO_URL"])

    trace_time = incident.alert_started_at or incident_time

    if trace_time.tzinfo is None:
        trace_time = trace_time.replace(tzinfo=timezone.utc)

    try:
        trace_evidence = await collect_trace_evidence(
            tempo=tempo,
            service=incident.service,
            incident_time=trace_time,
        )
    except (httpx.HTTPError, ValueError) as exc:
        trace_evidence = {
            "status": "unavailable",
            "error_type": type(exc).__name__,
        }

    print(
        "Trace evidence:",
        len(trace_evidence.get("traces", [])),
        "traces",
        flush=True,
    )

    context = {
        "incident": incident.model_dump(mode="json"),
        "baseline_evidence": baseline_summary,
        "alert_rule": alert_rule,
        "trace_evidence": trace_evidence

    }

    result = await agent.ainvoke(
    {
        "messages": [
            HumanMessage(
                content=(
                    "Investigate the following incident using "
                    "the available Prometheus tools.\n\n"
                    f"{json.dumps(context)}\n\n"
                    "Analyze the baseline evidence first. "
                    "Generate additional PromQL if useful. "
                    "Distinguish historical evidence from current metrics. "
                    "Explain your findings and cite the queries used. "
                    "Do not invent evidence or claim an unsupported root cause."
                )
            )
        ]
    },
        config={"recursion_limit": 25},
    )
    for i, message in enumerate(result["messages"]):
        print(f"\n--- Message {i}: {type(message).__name__} ---")
        print("Content:", repr(message.content)[:500])
        print("Tool calls:", getattr(message, "tool_calls", None))
        print("Metadata:", getattr(message, "response_metadata", {}))

    return {
        "incident_id": str(incident.id),
        "service": incident.service,
        "analysis": str(result["messages"][-1].content),
        "baseline": baseline,
    }