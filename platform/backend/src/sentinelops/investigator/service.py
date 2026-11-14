import json
import os
from datetime import timezone

from langchain_core.messages import HumanMessage

from sentinelops.incidents.schemas import Incident
from sentinelops.investigator.agent import build_agent
from sentinelops.investigator.evidence import collect_baseline
from sentinelops.investigator.prometheus import PrometheusClient


async def investigate_incident(incident: Incident) -> dict:
    prometheus = PrometheusClient(os.environ["PROMETHEUS_URL"])

    incident_time = incident.created_at

    # Older incidents may contain naive UTC timestamps.
    if incident_time.tzinfo is None:
        incident_time = incident_time.replace(tzinfo=timezone.utc)

    baseline = await collect_baseline(
        prometheus=prometheus,
        service=incident.service,
        incident_time=incident_time,
    )

    agent = build_agent()

    context = {
        "incident": incident.model_dump(mode="json"),
        "baseline_evidence": baseline,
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
    config={"recursion_limit": 15},
)

    return {
        "incident_id": str(incident.id),
        "service": incident.service,
        "analysis": str(result["messages"][-1].content),
        "baseline": baseline,
    }