import base64
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from relay.investigator.release import GitHubManifestClient, ReleaseLookupError
from relay.investigator.tools import get_demo_applied_manifest_image

COMMIT = "a" * 40
DIGEST = "sha256:" + "b" * 64
IMAGE = f"ghcr.io/thms0x/relay-demo-checkout@{DIGEST}"
PATH = "deploy/demo/checkout.yaml"
MANIFEST = f"""\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout
spec:
  template:
    spec:
      containers:
        - name: checkout
          image: {IMAGE}
---
apiVersion: v1
kind: Service
metadata:
  name: checkout
""".encode()


def github_file(content=MANIFEST, path=PATH):
    return {
        "type": "file",
        "path": path,
        "encoding": "base64",
        "size": len(content),
        "content": base64.b64encode(content).decode(),
    }


class ReleaseLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_pinned_image_at_exact_flux_commit(self):
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json=github_file())

        async with httpx.AsyncClient(
            base_url="https://api.github.com", transport=httpx.MockTransport(respond)
        ) as client:
            result = await GitHubManifestClient(client).image_at_revision(
                "checkout", f"main@sha1:{COMMIT}"
            )

        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].url.path, f"/repos/thms0x/relay/contents/{PATH}")
        self.assertEqual(requests[0].url.params["ref"], COMMIT)
        self.assertEqual(result["manifest_commit"], COMMIT)
        self.assertEqual(result["image"], IMAGE)
        self.assertEqual(result["digest"], DIGEST)

    async def test_rejects_unknown_service_and_non_applied_revision_before_fetch(self):
        def respond(request):
            self.fail(f"Unexpected network request: {request.url}")

        async with httpx.AsyncClient(
            base_url="https://api.github.com", transport=httpx.MockTransport(respond)
        ) as client:
            reader = GitHubManifestClient(client)
            with self.assertRaises(ReleaseLookupError):
                await reader.image_at_revision("other", f"main@sha1:{COMMIT}")
            with self.assertRaises(ReleaseLookupError):
                await reader.image_at_revision("checkout", "main@sha1:abc123")
            with self.assertRaises(ReleaseLookupError):
                await reader.image_at_revision("checkout", f"other@sha1:{COMMIT}")

    async def test_rejects_wrong_image_and_malformed_manifest(self):
        for content in (
            MANIFEST.replace(b"relay-demo-checkout", b"relay-demo-gateway"),
            MANIFEST.replace(b"@sha256:", b":latest # sha256:"),
            b"kind: Deployment\nmetadata: [invalid\n",
        ):
            with self.subTest(content=content[:60]):
                async with httpx.AsyncClient(
                    base_url="https://api.github.com",
                    transport=httpx.MockTransport(
                        lambda request: httpx.Response(200, json=github_file(content))
                    ),
                ) as client:
                    with self.assertRaises(ReleaseLookupError):
                        await GitHubManifestClient(client).image_at_revision(
                            "checkout", f"main@sha1:{COMMIT}"
                        )

    async def test_rejects_oversized_and_unexpected_file_responses(self):
        for payload in (
            {**github_file(), "size": 65537},
            {**github_file(), "path": "deploy/demo/gateway.yaml"},
            {**github_file(), "content": "not base64"},
        ):
            with self.subTest(payload=payload.get("path")):
                async with httpx.AsyncClient(
                    base_url="https://api.github.com",
                    transport=httpx.MockTransport(
                        lambda request: httpx.Response(200, json=payload)
                    ),
                ) as client:
                    with self.assertRaises(ReleaseLookupError):
                        await GitHubManifestClient(client).image_at_revision(
                            "checkout", f"main@sha1:{COMMIT}"
                        )

    async def test_tool_uses_applied_not_fetched_revision(self):
        status = {
            "observed_at": "2026-12-01T10:00:00+00:00",
            "last_applied_revision": f"main@sha1:{COMMIT}",
            "source_revision": "main@sha1:" + "c" * 40,
        }
        with (
            patch("relay.investigator.tools.FluxClient") as flux_class,
            patch("relay.investigator.tools.GitHubManifestClient") as git_class,
        ):
            flux_class.return_value.get_demo_status = AsyncMock(return_value=status)
            git_class.return_value.image_at_revision = AsyncMock(
                return_value={"image": IMAGE, "digest": DIGEST}
            )
            result = json.loads(
                await get_demo_applied_manifest_image.ainvoke({"service": "checkout"})
            )
            git_class.return_value.image_at_revision.assert_awaited_once_with(
                "checkout", f"main@sha1:{COMMIT}"
            )

        self.assertEqual(result["digest"], DIGEST)
        self.assertEqual(result["flux_observed_at"], status["observed_at"])
        self.assertEqual(result["flux_source_revision"], status["source_revision"])

    async def test_tool_reports_unavailable_revision(self):
        with patch("relay.investigator.tools.FluxClient") as flux_class:
            flux_class.return_value.get_demo_status = AsyncMock(
                return_value={"last_applied_revision": None}
            )
            result = json.loads(
                await get_demo_applied_manifest_image.ainvoke({"service": "checkout"})
            )

        self.assertEqual(result["error"], "Applied manifest image unavailable")
        self.assertEqual(result["error_type"], "ReleaseLookupError")
