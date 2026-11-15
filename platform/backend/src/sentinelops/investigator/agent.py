import os
from typing import Literal

from langchain_core.messages import SystemMessage, AIMessage
from langchain_groq import ChatGroq
from langgraph.graph import START, END, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from sentinelops.investigator.prompts import REPORT_PROMPT, INVESTIGATION_PROMPT
from sentinelops.investigator.tools import (
    discover_label_values,
    discover_metrics,
    query_prometheus,
)


def build_agent():
    tools = [
        discover_metrics,
        discover_label_values,
        query_prometheus,
    ]

    model = ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        temperature=0,
        reasoning_effort="low",
        max_tokens=4096,
    )

    model_with_tools = model.bind_tools(
        tools,
        parallel_tool_calls=False
        )

    # Node 1: Investigate the evidence.
    async def investigate_node(state: MessagesState):
        messages = state["messages"]

        tool_calls_used = sum(
            len(getattr(message, "tool_calls", []) or [])
            for message in messages
        )

        response = await model_with_tools.ainvoke(
            [
                SystemMessage(content=INVESTIGATION_PROMPT),
                *messages,
            ]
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
        response = await model.ainvoke(
            [
                SystemMessage(content=REPORT_PROMPT),
                *state["messages"],
            ]
        )

        print(
            "Report finish reason:",
            response.response_metadata.get("finish_reason"),
            flush=True,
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