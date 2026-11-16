import json
import os
from datetime import datetime

import httpx
from langchain_core.messages import HumanMessage

from sentinelops.investigator.agent import build_agent
from sentinelops.investigator.evidence import collect_baseline
from sentinelops.investigator.prometheus import PrometheusClient
from sentinelops.investigator.tempo import TempoClient
from sentinelops.investigator.trace_evidence import collect_trace_evidence


async def investigate(snapshot: dict, store) -> dict:
    start = datetime.fromisoformat(snapshot["window_start"])
    end = datetime.fromisoformat(snapshot["window_end"])
    model = f"groq:{os.getenv('GROQ_MODEL', 'openai/gpt-oss-20b')}"
    await store.metadata(model)
    prometheus = PrometheusClient(os.environ["PROMETHEUS_URL"])
    tempo = TempoClient(os.environ["TEMPO_URL"])
    services = sorted({alert["service"] for alert in snapshot["alerts"]})
    rules, baselines, traces = {}, {}, {}
    for name in sorted(
        {(a.get("labels") or {}).get("alertname") for a in snapshot["alerts"]}
        - {None, ""}
    ):
        try:
            rules[name] = await store.capture(
                "prometheus",
                "alert_rule",
                {"alertname": name},
                lambda: prometheus.get_alert_rule(name),
            )
        except (httpx.HTTPError, ValueError):
            rules[name] = None
    for service in services:
        baselines[service] = await collect_baseline(
            prometheus, service, start, end, store
        )
        try:
            traces[service] = await collect_trace_evidence(
                tempo, service, start, end, store
            )
        except (httpx.HTTPError, ValueError) as exc:
            traces[service] = {
                "status": "unavailable",
                "error_type": type(exc).__name__,
            }
    # Raw samples remain in the evidence table; provide a compact initial context.
    summary = {}
    for service, baseline in baselines.items():
        summary[service] = {
            name: {
                "query": data["query"],
                "recent_samples": [
                    sample for series in data["series"] for sample in series["values"]
                ][-3:],
            }
            for name, data in baseline["metrics"].items()
        }
    context = snapshot | {
        "baseline_evidence": summary,
        "alert_rules": rules,
        "trace_evidence": traces,
    }
    result = await build_agent(start, end, store).ainvoke(
        {
            "messages": [
                HumanMessage(
                    content=(
                        "Investigate the selected alerts within the assigned observation window. "
                        "Treat alert lifecycle and investigation execution as separate concepts. "
                        "Use the supplied evidence and cite executed queries.\n"
                        + json.dumps(context)
                    )
                )
            ]
        },
        config={"recursion_limit": 25},
    )
    analysis = result["messages"][-1].content
    if not isinstance(analysis, str) or not analysis.strip():
        raise ValueError("Agent returned an empty report")
    return {"analysis": analysis}
