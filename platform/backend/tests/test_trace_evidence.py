import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import httpx
from test_investigator import MemoryStore

from relay.investigator.tempo import TempoClient
from relay.investigator.trace_evidence import collect_trace_evidence


class TraceEvidenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.start = datetime(2026, 11, 16, 19, 35, tzinfo=timezone.utc)
        self.end = datetime(2026, 11, 16, 19, 40, tzinfo=timezone.utc)
        self.matches = [{"traceID": f"{number:032x}"} for number in range(1, 6)]

    async def test_error_traces_are_preferred_and_retrieval_is_bounded(self):
        tempo = AsyncMock()
        tempo.search_error_traces.return_value = self.matches
        tempo.get_trace.return_value = {"resourceSpans": []}
        store = MemoryStore()
        result = await collect_trace_evidence(
            tempo, "checkout", self.start, self.end, store
        )
        tempo.search_traces.assert_not_awaited()
        tempo.search_error_traces.assert_awaited_once_with(
            service="checkout", start=self.start, end=self.end, limit=5
        )
        self.assertEqual(result["search_scope"], "error_traces")
        self.assertEqual(result["matching_error_traces"], 5)
        self.assertEqual(result["matching_traces"], 5)
        self.assertEqual(len(result["traces"]), 3)
        self.assertEqual(tempo.get_trace.await_count, 3)

    async def test_general_traces_are_retained_when_error_search_is_empty(self):
        for status_key, method_key in (
            ("http.status_code", "http.method"),
            ("http.response.status_code", "http.request.method"),
        ):
            with self.subTest(status_key=status_key):
                tempo, store = AsyncMock(), MemoryStore()
                tempo.search_error_traces.return_value = []
                tempo.search_traces.return_value = self.matches[:1]
                span = {
                    "name": "GET /stock/{sku}",
                    "attributes": [
                        {"key": status_key, "value": {"intValue": 200}},
                        {"key": method_key, "value": {"stringValue": "GET"}},
                    ],
                }
                tempo.get_trace.return_value = {
                    "resourceSpans": [
                        {
                            "resource": {
                                "attributes": [
                                    {
                                        "key": "service.name",
                                        "value": {"stringValue": "inventory"},
                                    }
                                ]
                            },
                            "scopeSpans": [{"spans": [span]}],
                        }
                    ]
                }
                result = await collect_trace_evidence(
                    tempo, "inventory", self.start, self.end, store
                )
                tempo.search_traces.assert_awaited_once_with(
                    service="inventory", start=self.start, end=self.end, limit=5
                )
                self.assertEqual(result["search_scope"], "service_traces")
                self.assertEqual(result["matching_error_traces"], 0)
                self.assertEqual(result["matching_traces"], 1)
                self.assertEqual(
                    [step["name"] for step in store.steps],
                    [
                        "search_error_traces",
                        "search_traces",
                        "get_trace",
                    ],
                )
                self.assertEqual(store.steps[0]["result"], [])
                self.assertEqual(store.steps[1]["result"], self.matches[:1])
                summary = result["traces"][0]["spans"][0]
                self.assertEqual(summary["http_status"], 200)
                self.assertEqual(summary["method"], "GET")

    async def test_empty_service_search_keeps_zero_counts(self):
        tempo = AsyncMock()
        tempo.search_error_traces.return_value = []
        tempo.search_traces.return_value = []
        result = await collect_trace_evidence(
            tempo, "inventory", self.start, self.end, MemoryStore()
        )
        self.assertEqual(result["search_scope"], "service_traces")
        self.assertEqual(result["matching_traces"], 0)
        self.assertEqual(result["matching_error_traces"], 0)
        self.assertEqual(result["traces"], [])
        tempo.get_trace.assert_not_awaited()

    async def test_failed_error_search_is_not_reported_as_no_errors(self):
        tempo, store = AsyncMock(), MemoryStore()
        request = httpx.Request("GET", "http://tempo/api/search")
        tempo.search_error_traces.side_effect = httpx.ConnectError(
            "Tempo unavailable", request=request
        )
        with self.assertRaises(httpx.ConnectError):
            await collect_trace_evidence(
                tempo, "inventory", self.start, self.end, store
            )
        tempo.search_traces.assert_not_awaited()
        self.assertEqual(store.steps[0]["error"]["type"], "ConnectError")

    async def test_tempo_queries_keep_service_window_and_limit(self):
        real_client = httpx.AsyncClient
        seen = []

        def respond(request):
            seen.append(request.url.params)
            return httpx.Response(200, json={"traces": self.matches[:1]})

        transport = httpx.MockTransport(respond)
        with patch(
            "relay.investigator.tempo.httpx.AsyncClient",
            side_effect=lambda **kwargs: real_client(transport=transport, **kwargs),
        ):
            tempo = TempoClient("http://tempo")
            for method in (tempo.search_error_traces, tempo.search_traces):
                matches = await method('inventory"test', self.start, self.end, limit=5)
                self.assertEqual(matches, self.matches[:1])
        for query in seen:
            self.assertEqual(query["start"], str(int(self.start.timestamp())))
            self.assertEqual(query["end"], str(int(self.end.timestamp())))
            self.assertEqual(query["limit"], "5")
            self.assertIn('resource.service.name = "inventory\\"test"', query["q"])
        self.assertIn("span.http.status_code >= 400", seen[0]["q"])
        self.assertIn("span.http.response.status_code >= 400", seen[0]["q"])
        self.assertIn("status = error", seen[0]["q"])
