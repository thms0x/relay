import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from relay.investigator.release import recent_applied_images
from relay.investigator.tools import get_demo_recent_applied_images

CURRENT = "main@sha1:" + "a" * 40
PREVIOUS = "main@sha1:" + "b" * 40
FAILED = "main@sha1:" + "c" * 40
CURRENT_DIGEST = "sha256:" + "d" * 64
PREVIOUS_DIGEST = "sha256:" + "e" * 64


def snapshot(revision, status="ReconciliationSucceeded", first="2026-12-01T10:00:00Z"):
    return {
        "metadata": {"revision": revision},
        "lastReconciledStatus": status,
        "firstReconciled": first,
        "lastReconciled": "2026-12-01T11:00:00Z",
        "digest": "sha256:" + "f" * 64,
    }


class ReleaseHistoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_resolves_only_distinct_successful_flux_revisions(self):
        status = {
            "observed_at": "2026-12-01T12:00:00Z",
            "last_applied_revision": CURRENT,
            "source_revision": FAILED,
            "history": [
                snapshot(CURRENT),
                snapshot(FAILED, "ReconciliationFailed"),
                snapshot(PREVIOUS, first="2026-11-30T10:00:00Z"),
                snapshot(PREVIOUS, first="2026-11-29T10:00:00Z"),
            ],
        }
        reader = AsyncMock()
        reader.image_at_revision.side_effect = [
            {"digest": CURRENT_DIGEST},
            {"digest": PREVIOUS_DIGEST},
        ]

        result = await recent_applied_images("checkout", status, reader)

        self.assertEqual(
            [call.args[1] for call in reader.image_at_revision.await_args_list],
            [CURRENT, PREVIOUS],
        )
        self.assertEqual(result["current"]["digest"], CURRENT_DIGEST)
        self.assertEqual(len(result["previous_successful_reconciliations"]), 1)
        previous = result["previous_successful_reconciliations"][0]
        self.assertEqual(previous["digest"], PREVIOUS_DIGEST)
        self.assertTrue(previous["image_changed_from_current"])
        self.assertEqual(
            previous["flux_revision_first_reconciled"], "2026-11-30T10:00:00Z"
        )
        self.assertNotIn("healthy", previous)

    async def test_missing_older_manifest_does_not_hide_current_revision(self):
        status = {
            "last_applied_revision": CURRENT,
            "history": [snapshot(PREVIOUS)],
        }
        reader = AsyncMock()
        request = httpx.Request("GET", "https://api.github.com/manifest")
        reader.image_at_revision.side_effect = [
            {"digest": CURRENT_DIGEST},
            httpx.HTTPStatusError(
                "Missing", request=request, response=httpx.Response(404, request=request)
            ),
        ]

        result = await recent_applied_images("checkout", status, reader)

        self.assertEqual(result["current"]["digest"], CURRENT_DIGEST)
        self.assertEqual(
            result["previous_successful_reconciliations"][0]["lookup_error"],
            "HTTPStatusError",
        )
        self.assertNotIn("digest", result["previous_successful_reconciliations"][0])

    async def test_no_history_returns_no_invented_previous_release(self):
        reader = AsyncMock()
        reader.image_at_revision.return_value = {"digest": CURRENT_DIGEST}

        result = await recent_applied_images(
            "checkout", {"last_applied_revision": CURRENT, "history": []}, reader
        )

        self.assertEqual(result["previous_successful_reconciliations"], [])
        self.assertEqual(result["flux_history_entries_considered"], 0)
        reader.image_at_revision.assert_awaited_once_with("checkout", CURRENT)

    async def test_history_lookup_stops_at_five_snapshots(self):
        reader = AsyncMock()
        reader.image_at_revision.return_value = {"digest": CURRENT_DIGEST}

        result = await recent_applied_images(
            "checkout",
            {
                "last_applied_revision": CURRENT,
                "history": [snapshot(CURRENT)] * 5 + [snapshot(PREVIOUS)],
            },
            reader,
        )

        self.assertEqual(result["previous_successful_reconciliations"], [])
        self.assertEqual(result["flux_history_entries_considered"], 5)
        self.assertTrue(result["flux_history_at_limit"])
        reader.image_at_revision.assert_awaited_once_with("checkout", CURRENT)

    async def test_agent_tool_returns_bounded_history_result(self):
        status = {
            "observed_at": "2026-12-01T12:00:00Z",
            "last_applied_revision": CURRENT,
            "history": [snapshot(PREVIOUS)],
        }
        with (
            patch("relay.investigator.tools.FluxClient") as flux_class,
            patch("relay.investigator.tools.GitHubManifestClient") as git_class,
        ):
            flux_class.return_value.get_demo_status = AsyncMock(return_value=status)
            git_class.return_value.image_at_revision = AsyncMock(
                side_effect=[
                    {"digest": CURRENT_DIGEST},
                    {"digest": PREVIOUS_DIGEST},
                ]
            )
            result = json.loads(
                await get_demo_recent_applied_images.ainvoke({"service": "checkout"})
            )

        self.assertEqual(result["current"]["digest"], CURRENT_DIGEST)
        self.assertEqual(
            result["previous_successful_reconciliations"][0]["digest"],
            PREVIOUS_DIGEST,
        )
