import json
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from relay.investigator.agent import build_agent
from relay.investigator.release import ReleaseLookupError, historical_release_window
from relay.investigator.tools import (
    make_tempo_tools,
    query_historical_release_metrics,
)

OLD = "main@sha1:" + "a" * 40
NEW = "main@sha1:" + "b" * 40
UNAPPLIED = "main@sha1:" + "c" * 40


def snapshot(revision, first, status="ReconciliationSucceeded"):
    return {
        "metadata": {"revision": revision},
        "firstReconciled": first,
        "lastReconciledStatus": status,
    }


def flux_status(new_first="2026-12-01T22:15:00Z"):
    return {
        "observed_at": "2026-12-02T10:00:00Z",
        "last_applied_revision": NEW,
        "history": [
            snapshot(NEW, new_first),
            snapshot(UNAPPLIED, "2026-12-01T22:00:00Z", "ReconciliationFailed"),
            snapshot(OLD, "2026-12-01T21:28:00Z"),
        ],
    }


class HistoricalTelemetryTests(unittest.IsolatedAsyncioTestCase):
    def test_agent_exposes_both_historical_telemetry_tools(self):
        names = []

        class Model:
            model_name = "stub"

            def __init__(self, **kwargs):
                pass

            def bind_tools(self, tools, **kwargs):
                names.extend(item.name for item in tools)
                return self

        at = datetime(2026, 12, 2, 9, tzinfo=timezone.utc)
        with (
            patch.dict("os.environ", {"TEMPO_URL": "http://tempo"}),
            patch("relay.investigator.agent.ChatGroq", Model),
        ):
            build_agent(at, at, None)

        self.assertIn("query_historical_release_metrics", names)
        self.assertIn("search_historical_release_traces", names)

    def test_window_is_bounded_by_next_successful_revision(self):
        window = historical_release_window("checkout", OLD, flux_status())
        self.assertEqual(
            window["window_start"],
            datetime(2026, 12, 1, 21, 35, tzinfo=timezone.utc),
        )
        self.assertEqual(
            window["window_end"],
            datetime(2026, 12, 1, 22, 5, tzinfo=timezone.utc),
        )

        short = historical_release_window(
            "checkout", OLD, flux_status("2026-12-01T21:40:00Z")
        )
        self.assertEqual(
            short["window_end"],
            datetime(2026, 12, 1, 21, 40, tzinfo=timezone.utc),
        )

    def test_rejects_unverified_and_too_short_windows(self):
        for revision in (NEW, UNAPPLIED, "main@sha1:abc123"):
            with self.subTest(revision=revision), self.assertRaises(ReleaseLookupError):
                historical_release_window("checkout", revision, flux_status())

        with self.assertRaises(ReleaseLookupError):
            historical_release_window(
                "checkout", OLD, flux_status("2026-12-01T21:32:00Z")
            )

    async def test_metrics_query_uses_release_window_outside_incident(self):
        prometheus = AsyncMock()
        prometheus.range_query.return_value = [
            {
                "metric": {"job": "checkout"},
                "values": [[1796160600, "0.01"]],
            }
        ]
        with (
            patch("relay.investigator.tools.FluxClient") as flux_class,
            patch("relay.investigator.tools.get_prometheus", return_value=prometheus),
        ):
            flux_class.return_value.get_demo_status = AsyncMock(
                return_value=flux_status()
            )
            result = json.loads(
                await query_historical_release_metrics.ainvoke(
                    {
                        "service": "checkout",
                        "applied_revision": OLD,
                        "expression": 'rate(http_requests_total{job="checkout"}[5m])',
                    }
                )
            )

        self.assertEqual(result["applied_revision"], OLD)
        self.assertEqual(result["window_start"], "2026-12-01T21:35:00+00:00")
        self.assertEqual(result["window_end"], "2026-12-01T22:05:00+00:00")
        self.assertEqual(result["series"][0]["metric"], {"job": "checkout"})
        self.assertEqual(prometheus.range_query.await_args.kwargs["step"], "90s")
        self.assertEqual(
            prometheus.range_query.await_args.kwargs["start"],
            datetime(2026, 12, 1, 21, 35, tzinfo=timezone.utc),
        )

    async def test_traces_can_be_inspected_after_historical_search(self):
        tempo = AsyncMock()
        tempo.search_error_traces.return_value = [
            {"traceID": "a" * 32, "rootServiceName": "checkout"}
        ]
        tempo.search_traces.return_value = [
            {"traceID": "b" * 32, "rootServiceName": "checkout"}
        ]
        tempo.get_trace.return_value = {"resourceSpans": []}
        incident_time = datetime(2026, 12, 2, 9, tzinfo=timezone.utc)
        tools = {
            item.name: item for item in make_tempo_tools(tempo, incident_time, incident_time)
        }

        with patch("relay.investigator.tools.FluxClient") as flux_class:
            flux_class.return_value.get_demo_status = AsyncMock(
                return_value=flux_status()
            )
            found = json.loads(
                await tools["search_historical_release_traces"].ainvoke(
                    {"service": "checkout", "applied_revision": OLD}
                )
            )

        self.assertEqual(found["error_traces"][0]["trace_id"], "a" * 32)
        self.assertEqual(found["service_traces"][0]["trace_id"], "b" * 32)
        self.assertEqual(
            tempo.search_error_traces.await_args.args[1],
            datetime(2026, 12, 1, 21, 35, tzinfo=timezone.utc),
        )
        self.assertEqual(tempo.search_traces.await_args.kwargs["limit"], 5)
        inspected = json.loads(
            await tools["inspect_incident_trace"].ainvoke({"trace_id": "a" * 32})
        )
        self.assertEqual(inspected["trace_id"], "a" * 32)

    async def test_no_query_for_revision_missing_from_flux_history(self):
        prometheus = AsyncMock()
        with (
            patch("relay.investigator.tools.FluxClient") as flux_class,
            patch("relay.investigator.tools.get_prometheus", return_value=prometheus),
        ):
            flux_class.return_value.get_demo_status = AsyncMock(
                return_value=flux_status()
            )
            result = json.loads(
                await query_historical_release_metrics.ainvoke(
                    {"service": "checkout", "applied_revision": UNAPPLIED, "expression": "up"}
                )
            )

        self.assertEqual(result["error"], "Historical release window unavailable")
        prometheus.range_query.assert_not_awaited()
