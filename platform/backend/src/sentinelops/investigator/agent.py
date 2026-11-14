import os
from re import S

from langchain_core.messages import SystemMessage
from langchain_groq import ChatGroq
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from sentinelops.investigator.tools import (
    discover_label_values,
    discover_metrics,
    query_prometheus,
)


SYSTEM_PROMPT = """
You are SentinelOps, a read-only SRE investigator.

Your job is to investigate services using real Prometheus evidence.

Rules:
- Discover available metrics and label values before generating PromQL.
- Never invent service names, metrics, labels, or metric values.
- Generate PromQL based on discovered telemetry.
- Use the tools to execute queries.
- If a query returns no data, say so.
- Explain findings and include the PromQL used.
- Never claim a root cause without supporting evidence.
"""

def build_agent():
    tools = [
        discover_metrics,
        discover_label_values,
        query_prometheus,
    ]

    model = ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        temperature=0
    )

    model_with_tools = model.bind_tools(tools)

    async def agent_node(state: MessagesState):
        response = await model_with_tools.ainvoke(
            [
            SystemMessage(content=SYSTEM_PROMPT),
            *state["messages"],
            ]
        )

        return {"messages": [response]}

    graph = StateGraph(MessagesState)

    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(tools))

    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")

    return graph.compile()
    