import json
import os
from datetime import datetime
from typing import Literal

import httpx
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_groq import ChatGroq
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from relay.investigator.prompts import INVESTIGATION_PROMPT, REPORT_PROMPT
from relay.investigator.tempo import TempoClient
from relay.investigator.tools import (
    compare_demo_release_source,
    discover_label_values,
    discover_metrics,
    get_demo_applied_manifest_image,
    get_demo_flux_status,
    get_demo_image_source_revision,
    get_demo_recent_applied_images,
    inspect_demo_source_commit,
    make_instant_query_tool,
    make_tempo_tools,
    make_window_query_tool,
    query_historical_release_metrics,
)


def build_agent(start: datetime, end: datetime, store):
    tempo = TempoClient(os.environ["TEMPO_URL"])

    tools = [
        get_demo_flux_status,
        get_demo_applied_manifest_image,
        get_demo_recent_applied_images,
        get_demo_image_source_revision,
        compare_demo_release_source,
        inspect_demo_source_commit,
        discover_metrics,
        discover_label_values,
        make_instant_query_tool(end),
        make_window_query_tool(start, end),
        query_historical_release_metrics,
        *make_tempo_tools(tempo, start, end),
    ]

    model = ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        temperature=0,
        reasoning_effort="low",
        max_tokens=3072,
    )

    def record_tool(original):
        async def recorded(**arguments):
            try:
                return await store.capture(
                    "tool",
                    original.name,
                    arguments,
                    lambda: original.ainvoke(arguments),
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in (400, 422):
                    raise
                message = (
                    "Telemetry query was rejected; check its syntax and result type."
                )
                try:
                    payload = exc.response.json()
                except ValueError:
                    payload = None
                if isinstance(payload, dict) and isinstance(payload.get("error"), str):
                    message = payload["error"][:1000]
                return json.dumps(
                    {
                        "error": "query_rejected",
                        "status_code": exc.response.status_code,
                        "message": message,
                    }
                )

        return original.model_copy(update={"coroutine": recorded})

    tools = [record_tool(item) for item in tools]
    # Tool selection needs a short response. Reserve the larger output budget
    # for the final report so growing evidence does not exceed provider limits.
    model_with_tools = model.bind_tools(
        tools, parallel_tool_calls=False, max_tokens=1024
    )
    model_name = f"groq:{model.model_name}"

    async def invoke(recorded_model, messages, stage):
        step = await store.start_step("agent", stage, {"model": model_name})
        try:
            response = await recorded_model.ainvoke(messages)
        except Exception as exc:
            await store.finish_step(
                step,
                error={"type": type(exc).__name__, "message": "Model request failed"},
            )
            raise
        usage = response.usage_metadata or {}
        await store.metadata(model_name, usage)
        await store.finish_step(step, result={"usage": usage, "model": model_name})
        return response

    # Node 1: Investigate the evidence.
    async def investigate_node(state: MessagesState):
        messages = state["messages"]

        response = await invoke(
            model_with_tools,
            [
                SystemMessage(content=INVESTIGATION_PROMPT),
                *messages,
            ],
            "collect_evidence",
        )

        print(
            "Investigation tools:",
            [call["name"] for call in response.tool_calls],
            flush=True,
        )

        return {"messages": [response]}

    # Decide whether to collect more evidence or write the report.
    def route_investigation(
        state: MessagesState,
    ) -> Literal["tools", "report"]:
        last_message = state["messages"][-1]

        if getattr(last_message, "tool_calls", None):
            return "tools"

        return "report"

    # Node 2: Write the final report without tools.
    async def report_node(state: MessagesState):
        # The original incident + historical baseline.
        original_input = next(
            message.content
            for message in state["messages"]
            if isinstance(message, HumanMessage)
        )

        # Only results from tools that actually executed.
        tool_results = [
            {
                "tool": message.name,
                "result": message.content,
            }
            for message in state["messages"]
            if isinstance(message, ToolMessage)
        ]

        response = await invoke(
            model,
            [
                SystemMessage(content=REPORT_PROMPT),
                HumanMessage(
                    content=(
                        f"Incident and baseline evidence:\n{original_input}\n\n"
                        "Executed tool results (empty means no tools ran):\n"
                        f"{json.dumps(tool_results, default=str)}"
                    )
                ),
            ],
            "write_report",
        )

        if not isinstance(response.content, str) or not response.content.strip():
            raise RuntimeError("AI returned an empty incident report")

        return {"messages": [response]}

    graph = StateGraph(MessagesState)

    graph.add_node("investigate", investigate_node)
    graph.add_node("tools", ToolNode(tools))
    graph.add_node("report", report_node)

    graph.add_edge(START, "investigate")

    graph.add_conditional_edges(
        "investigate",
        route_investigation,
        {
            "tools": "tools",
            "report": "report",
        },
    )

    graph.add_edge("tools", "investigate")
    graph.add_edge("report", END)

    return graph.compile()
