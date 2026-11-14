import os
from re import S

from langchain_core.messages import SystemMessage
from langchain_groq import ChatGroq
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from sentinelops.investigator.prompts import REPORT_PROMPT, SYSTEM_PROMPT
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

    async def agent_node(state: MessagesState):
        response = await model_with_tools.ainvoke(
            [
            SystemMessage(content=SYSTEM_PROMPT),
            *state["messages"],
            ]
        )

        print(
            "Finish reason:",
            response.response_metadata.get("finish_reason"),
            flush=True,
        )
        print(
        "Token usage:",
        response.response_metadata.get("token_usage"),
        flush=True,
        )

        print(
            "AI requested tools:",
            [(call["name"], call["args"]) for call in response.tool_calls],
            flush=True,
        )
        print("AI response:", repr(response.content)[:300], flush=True)

        return {"messages": [response]}

    graph = StateGraph(MessagesState)

    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(tools))

    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")

    return graph.compile()
    