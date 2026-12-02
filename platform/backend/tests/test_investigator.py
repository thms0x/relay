import json
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import ValidationError

from relay.investigations.schemas import CreateInvestigation
from relay.investigator.agent import build_agent
from relay.investigator.flux import FluxClient
from relay.investigator.service import investigate
from relay.investigator.tools import get_demo_flux_status, make_instant_query_tool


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
    async def test_flux_client_distinguishes_applied_and_fetched_revisions(self):
        kustomization = {
            "status": {
                "lastAppliedRevision": "main@sha1:abc123",
                "lastAttemptedRevision": "main@sha1:def456",
                "conditions": [{"type": "Ready", "status": "False"}],
                "history": [{"metadata": {"revision": str(i)}} for i in range(6)],
            }
        }
        source = {"status": {"artifact": {"revision": "main@sha1:def456"}}}

        with patch.object(
            FluxClient, "_get", new_callable=AsyncMock, side_effect=[kustomization, source]
        ) as get:
            result = await FluxClient().get_demo_status()

        self.assertEqual(get.await_count, 2)
        self.assertEqual(result["last_applied_revision"], "main@sha1:abc123")
        self.assertEqual(result["last_attempted_revision"], "main@sha1:def456")
        self.assertEqual(result["source_revision"], "main@sha1:def456")
        self.assertEqual(result["ready"]["status"], "False")
        self.assertEqual(len(result["history"]), 5)

    async def test_agent_records_flux_status_as_tool_evidence(self):
        status = {
            "last_applied_revision": "main@sha1:abc123",
            "source_revision": "main@sha1:def456",
            "ready": {"type": "Ready", "status": "True"},
        }
        store = MemoryStore()
        available_tools = []

        class Model:
            model_name = "stub"

            def __init__(self, **kwargs):
                self.calls = 0

            def bind_tools(self, tools, **kwargs):
                available_tools.extend(item.name for item in tools)
                return self

            async def ainvoke(self, messages):
                self.calls += 1
                if self.calls == 1:
                    return AIMessage(
                        content="",
                        tool_calls=[
                            {
                                "id": "flux-status",
                                "name": "get_demo_flux_status",
                                "args": {},
                                "type": "tool_call",
                            }
                        ],
                    )
                return AIMessage(content="Evidence collected")

        with (
            patch.dict("os.environ", {"TEMPO_URL": "http://tempo"}),
            patch("relay.investigator.agent.ChatGroq", Model),
            patch("relay.investigator.tools.FluxClient") as client_class,
        ):
            client_class.return_value.get_demo_status = AsyncMock(return_value=status)
            at = datetime(2026, 11, 16, tzinfo=timezone.utc)
            result = await build_agent(at, at, store).ainvoke(
                {"messages": [("human", "Investigate checkout")]}
            )

        flux_step = next(
            step for step in store.steps if step["name"] == "get_demo_flux_status"
        )
        self.assertIn("get_demo_flux_status", available_tools)
        self.assertEqual(flux_step["arguments"], {})
        self.assertEqual(json.loads(flux_step["result"]), status)
        self.assertIn("Evidence collected", result["messages"][-1].content)

    async def test_flux_tool_reports_unavailable_api(self):
        with patch("relay.investigator.tools.FluxClient") as client_class:
            client_class.return_value.get_demo_status = AsyncMock(
                side_effect=httpx.ConnectError("API unavailable")
            )
            result = json.loads(await get_demo_flux_status.ainvoke({}))

        self.assertEqual(result["error"], "Flux status unavailable")
        self.assertEqual(result["error_type"], "ConnectError")

    async def test_agent_corrects_rejected_query_and_preserves_failed_evidence(self):
        bad = 'up{job="inventory"}[30m]'
        corrected = 'up{job="inventory"}'
        detail = 'invalid expression type "range vector" for range query'
        start = datetime(2026, 11, 16, 19, 35, tzinfo=timezone.utc)
        end = datetime(2026, 11, 16, 19, 40, tzinfo=timezone.utc)

        for status, body in (
            (400, json.dumps({"error": detail})),
            (422, json.dumps({"error": detail})),
            (400, "Bad request"),
        ):
            with self.subTest(status=status, body=body):
                telemetry, store, feedback = Telemetry(), MemoryStore(), []
                expressions = []

                async def range_query(expression, start, end, step):
                    expressions.append(expression)
                    if expression == bad:
                        request = httpx.Request(
                            "GET", "http://prometheus/api/v1/query_range"
                        )
                        response = httpx.Response(status, text=body, request=request)
                        response.raise_for_status()
                    return [{"metric": {}, "values": [[123, "1"]]}]

                telemetry.range_query = range_query

                class Model:
                    model_name = "stub"

                    def __init__(self, **kwargs):
                        self.calls = 0

                    def bind_tools(self, tools, **kwargs):
                        return self

                    async def ainvoke(self, messages):
                        self.calls += 1
                        if self.calls == 2:
                            feedback.append(json.loads(messages[-1].content))
                        if self.calls <= 2:
                            return AIMessage(
                                content="",
                                tool_calls=[
                                    {
                                        "id": f"query-{self.calls}",
                                        "name": "query_incident_metrics",
                                        "args": {
                                            "expression": bad
                                            if self.calls == 1
                                            else corrected
                                        },
                                        "type": "tool_call",
                                    }
                                ],
                            )
                        return AIMessage(content="Corrected query supports this report")

                with (
                    patch.dict("os.environ", {"TEMPO_URL": "http://tempo"}),
                    patch("relay.investigator.agent.ChatGroq", Model),
                    patch(
                        "relay.investigator.tools.get_prometheus",
                        return_value=telemetry,
                    ),
                ):
                    result = await build_agent(start, end, store).ainvoke(
                        {"messages": [("human", "Investigate Inventory")]}
                    )
                self.assertEqual(expressions, [bad, corrected])
                self.assertEqual(feedback[0]["error"], "query_rejected")
                self.assertEqual(feedback[0]["status_code"], status)
                if body.startswith("{"):
                    self.assertEqual(feedback[0]["message"], detail)
                else:
                    self.assertIn("query was rejected", feedback[0]["message"])
                steps = [s for s in store.steps if s["source"] == "tool"]
                self.assertEqual(steps[0]["arguments"], {"expression": bad})
                self.assertEqual(steps[0]["error"]["type"], "HTTPStatusError")
                self.assertIsNotNone(steps[1]["result"])
                self.assertIn("Corrected query", result["messages"][-1].content)
                self.assertEqual(
                    len([m for m in result["messages"] if isinstance(m, ToolMessage)]),
                    2,
                )

    async def test_unexpected_tool_http_errors_still_propagate(self):
        for status in (401, 500):
            with self.subTest(status=status):
                telemetry, store = Telemetry(), MemoryStore()

                async def range_query(**kwargs):
                    request = httpx.Request(
                        "GET", "http://prometheus/api/v1/query_range"
                    )
                    httpx.Response(status, request=request).raise_for_status()

                telemetry.range_query = range_query

                class Model:
                    model_name = "stub"

                    def __init__(self, **kwargs):
                        pass

                    def bind_tools(self, tools, **kwargs):
                        return self

                    async def ainvoke(self, messages):
                        return AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "id": "query",
                                    "name": "query_incident_metrics",
                                    "args": {"expression": "up"},
                                    "type": "tool_call",
                                }
                            ],
                        )

                with (
                    patch.dict("os.environ", {"TEMPO_URL": "http://tempo"}),
                    patch("relay.investigator.agent.ChatGroq", Model),
                    patch(
                        "relay.investigator.tools.get_prometheus",
                        return_value=telemetry,
                    ),
                    self.assertRaises(httpx.HTTPStatusError),
                ):
                    at = datetime(2026, 11, 16, tzinfo=timezone.utc)
                    await build_agent(at, at, store).ainvoke(
                        {"messages": [("human", "Investigate Inventory")]}
                    )
                failed = next(s for s in store.steps if s.get("error"))
                self.assertEqual(failed["error"]["type"], "HTTPStatusError")

    async def test_agent_persists_tool_results_model_usage_and_report(self):
        telemetry, store = Telemetry(), MemoryStore()
        model_options = {}

        class Model:
            model_name = "stub"

            def __init__(self, **kwargs):
                self.calls = 0
                model_options.update(kwargs)

            def bind_tools(self, tools, **kwargs):
                model_options["tool_max_tokens"] = kwargs.get("max_tokens")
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
            patch("relay.investigator.agent.ChatGroq", Model),
            patch("relay.investigator.tools.get_prometheus", return_value=telemetry),
        ):
            result = await build_agent(start, end, store).ainvoke(
                {"messages": [("human", "Investigate up")]}
            )
        self.assertIn("Saved findings", result["messages"][-1].content)
        self.assertEqual(model_options["tool_max_tokens"], 1024)
        self.assertEqual(model_options["max_tokens"], 3072)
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
                "relay.investigator.service.PrometheusClient",
                return_value=telemetry,
            ),
            patch("relay.investigator.service.TempoClient", return_value=telemetry),
            patch("relay.investigator.service.build_agent", return_value=Graph()),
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
        with patch("relay.investigator.tools.get_prometheus", return_value=telemetry):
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
