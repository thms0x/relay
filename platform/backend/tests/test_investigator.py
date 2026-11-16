import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from langchain_core.messages import AIMessage
from pydantic import ValidationError

from sentinelops.investigations.schemas import CreateInvestigation
from sentinelops.investigator.agent import build_agent
from sentinelops.investigator.service import investigate
from sentinelops.investigator.tools import make_instant_query_tool


class MemoryStore:
    def __init__(self):
        self.steps = []
        self.models = []

    async def metadata(self, model, usage=None):
        self.models.append((model, usage))

    async def start_step(self, source, name, arguments):
        self.steps.append({"source": source, "name": name, "arguments": arguments})
        return len(self.steps) - 1

    async def finish_step(self, step, result=None, error=None):
        self.steps[step].update(result=result, error=error)

    async def capture(self, source, name, arguments, operation):
        step = await self.start_step(source, name, arguments)
        try:
            result = await operation()
        except Exception as error:
            await self.finish_step(step, error={"type": type(error).__name__})
            raise
        await self.finish_step(step, result=result)
        return result


class Telemetry:
    def __init__(self, *args, **kwargs):
        self.windows = []

    async def get_alert_rule(self, name):
        return {"name": name, "expression": "up == 0"}

    async def range_query(self, expression, start, end, step):
        self.windows.append((start, end))
        return [{"metric": {}, "values": [[123, "1"]]}]

    async def instant_query(self, expression, at=None):
        self.instant_at = at
        return []

    async def search_error_traces(self, service, start, end, limit):
        return [{"traceID": "a" * 32}]

    async def get_trace(self, trace_id):
        return {"resourceSpans": []}


class InvestigatorTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_persists_tool_results_model_usage_and_report(self):
        telemetry, store = Telemetry(), MemoryStore()

        class Model:
            model_name = "stub"

            def __init__(self, **kwargs):
                self.calls = 0

            def bind_tools(self, tools, **kwargs):
                return self

            async def ainvoke(self, messages):
                self.calls += 1
                if self.calls == 1:
                    return AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "id": "call-1",
                                "name": "query_incident_metrics",
                                "args": {"expression": "up"},
                                "type": "tool_call",
                            }
                        ],
                        usage_metadata={
                            "input_tokens": 2,
                            "output_tokens": 1,
                            "total_tokens": 3,
                        },
                    )
                return AIMessage(
                    content="Finished collecting evidence"
                    if self.calls == 2
                    else "## Report\nSaved findings"
                )

        start, end = (
            datetime(2026, 11, 15, 10, tzinfo=timezone.utc),
            datetime(2026, 11, 15, 11, tzinfo=timezone.utc),
        )
        with (
            patch.dict("os.environ", {"TEMPO_URL": "http://tempo"}),
            patch("sentinelops.investigator.agent.ChatGroq", Model),
            patch(
                "sentinelops.investigator.tools.get_prometheus", return_value=telemetry
            ),
        ):
            result = await build_agent(start, end, store).ainvoke(
                {"messages": [("human", "Investigate up")]}
            )
        self.assertIn("Saved findings", result["messages"][-1].content)
        self.assertEqual(telemetry.windows, [(start, end)])
        tool = next(step for step in store.steps if step["source"] == "tool")
        self.assertEqual(tool["name"], "query_incident_metrics")
        self.assertIn("window_start", tool["result"])
        self.assertTrue(
            any(usage and usage["total_tokens"] == 3 for _, usage in store.models)
        )

    async def test_collectors_retain_rules_metrics_traces_for_all_selected_services(
        self,
    ):
        telemetry, store = Telemetry(), MemoryStore()
        snapshot = {
            "alerts": [
                {"service": "checkout", "labels": {"alertname": "HighErrors"}},
                {"service": "inventory", "labels": {"alertname": "Unavailable"}},
            ],
            "window_start": "2026-11-15T10:00:00+00:00",
            "window_end": "2026-11-15T10:10:00+00:00",
        }

        class Graph:
            async def ainvoke(self, *args, **kwargs):
                return {"messages": [AIMessage(content="Report")]}

        with (
            patch.dict(
                "os.environ",
                {"PROMETHEUS_URL": "http://prometheus", "TEMPO_URL": "http://tempo"},
            ),
            patch(
                "sentinelops.investigator.service.PrometheusClient",
                return_value=telemetry,
            ),
            patch(
                "sentinelops.investigator.service.TempoClient", return_value=telemetry
            ),
            patch("sentinelops.investigator.service.build_agent", return_value=Graph()),
        ):
            result = await investigate(snapshot, store)
        self.assertEqual(result["analysis"], "Report")
        self.assertEqual(len([s for s in store.steps if s["name"] == "alert_rule"]), 2)
        self.assertEqual(len([s for s in store.steps if s["name"] == "get_trace"]), 2)
        self.assertEqual(
            {
                s["arguments"]["service"]
                for s in store.steps
                if s["name"] == "request_rate"
            },
            {"checkout", "inventory"},
        )
        self.assertTrue(all(s["result"] is not None for s in store.steps))

    async def test_instant_queries_use_window_end(self):
        telemetry = Telemetry()
        end = datetime(2026, 11, 15, 11, tzinfo=timezone.utc)
        with patch(
            "sentinelops.investigator.tools.get_prometheus", return_value=telemetry
        ):
            await make_instant_query_tool(end).ainvoke({"expression": "up"})
        self.assertEqual(telemetry.instant_at, end)

    async def test_invalid_observation_windows_are_rejected(self):
        for start, end in [
            ("2026-11-15T10:00:00", "2026-11-15T11:00:00Z"),
            ("2026-11-15T11:00:00Z", "2026-11-15T10:00:00Z"),
            ("2026-11-15T10:00:00Z", "2026-11-17T10:00:00Z"),
        ]:
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                CreateInvestigation(
                    alert_ids=["11111111-1111-4111-8111-111111111111"],
                    window_start=start,
                    window_end=end,
                )
