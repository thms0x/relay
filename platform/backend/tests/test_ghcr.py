import hashlib
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from relay.investigator.ghcr import GHCRClient, ImageMetadataError
from relay.investigator.tools import get_demo_image_source_revision


def encoded(payload: dict) -> tuple[bytes, str]:
    body = json.dumps(payload, separators=(",", ":")).encode()
    return body, f"sha256:{hashlib.sha256(body).hexdigest()}"


class GHCRTests(unittest.IsolatedAsyncioTestCase):
    async def test_index_requires_one_revision_across_platforms(self):
        documents = {}
        entries = []
        for architecture, revision in (("amd64", "a" * 40), ("arm64", "b" * 40)):
            config, config_digest = encoded(
                {"config": {"Labels": {"org.opencontainers.image.revision": revision}}}
            )
            manifest, manifest_digest = encoded(
                {
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "config": {"digest": config_digest},
                }
            )
            documents[f"/blobs/{config_digest}"] = (config, "application/octet-stream")
            documents[f"/manifests/{manifest_digest}"] = (
                manifest,
                "application/vnd.oci.image.manifest.v1+json",
            )
            entries.append(
                {
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "digest": manifest_digest,
                    "platform": {"os": "linux", "architecture": architecture},
                }
            )
        index, digest = encoded(
            {"mediaType": "application/vnd.oci.image.index.v1+json", "manifests": entries}
        )
        documents[f"/manifests/{digest}"] = (
            index,
            "application/vnd.oci.image.index.v1+json",
        )

        def registry(request: httpx.Request) -> httpx.Response:
            body, media_type = next(
                (value for path, value in documents.items() if request.url.path.endswith(path)),
                (None, None),
            )
            if body is None:
                return httpx.Response(404)
            return httpx.Response(200, content=body, headers={"Content-Type": media_type})

        async with httpx.AsyncClient(transport=httpx.MockTransport(registry)) as client:
            with self.assertRaisesRegex(ImageMetadataError, "different source revisions"):
                await GHCRClient(client).source_revision("checkout", digest)

    async def test_reads_source_revision_from_exact_digest(self):
        commit = "a" * 40
        config, config_digest = encoded(
            {"config": {"Labels": {"org.opencontainers.image.revision": commit}}}
        )
        manifest, digest = encoded(
            {
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
                "config": {"digest": config_digest},
            }
        )
        requested = []

        def registry(request: httpx.Request) -> httpx.Response:
            requested.append((request.url.path, request.headers.get("authorization")))
            if request.url.path == "/token":
                self.assertEqual(
                    request.url.params["scope"],
                    "repository:thms0x/relay-demo-checkout:pull",
                )
                return httpx.Response(200, json={"token": "pull-token"})
            if request.headers.get("authorization") != "Bearer pull-token":
                return httpx.Response(
                    401,
                    headers={
                        "WWW-Authenticate": (
                            'Bearer realm="https://ghcr.io/token",'
                            'service="ghcr.io",'
                            'scope="repository:thms0x/relay-demo-checkout:pull"'
                        )
                    },
                )
            if request.url.path.endswith(f"/manifests/{digest}"):
                return httpx.Response(
                    200,
                    content=manifest,
                    headers={"Content-Type": "application/vnd.oci.image.manifest.v1+json"},
                )
            if request.url.path.endswith(f"/blobs/{config_digest}"):
                return httpx.Response(200, content=config)
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(registry)) as client:
            result = await GHCRClient(client).source_revision("checkout", digest)

        self.assertEqual(result["source_revision_label"], commit)
        self.assertEqual(
            result["image"], f"ghcr.io/thms0x/relay-demo-checkout@{digest}"
        )
        self.assertEqual([path for path, _ in requested].count("/token"), 1)
        self.assertEqual(len(requested), 4)

    async def test_rejects_unexpected_registry_content(self):
        _, digest = encoded({"expected": True})

        def registry(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=b'{"expected":false}',
                headers={"Content-Type": "application/vnd.oci.image.manifest.v1+json"},
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(registry)) as client:
            with self.assertRaisesRegex(ImageMetadataError, "does not match"):
                await GHCRClient(client).source_revision("checkout", digest)

    async def test_rejects_unknown_service_before_any_request(self):
        def registry(request: httpx.Request) -> httpx.Response:
            self.fail("Invalid image input must not make a registry request")

        async with httpx.AsyncClient(transport=httpx.MockTransport(registry)) as client:
            with self.assertRaises(ImageMetadataError):
                await GHCRClient(client).source_revision("unknown", "sha256:" + "a" * 64)
            with self.assertRaises(ImageMetadataError):
                await GHCRClient(client).source_revision("checkout", "latest")

    async def test_tool_returns_unavailable_when_registry_fails(self):
        with patch("relay.investigator.tools.GHCRClient") as client_class:
            client_class.return_value.source_revision = AsyncMock(
                side_effect=httpx.ConnectError("Registry unavailable")
            )
            result = json.loads(
                await get_demo_image_source_revision.ainvoke(
                    {"service": "checkout", "digest": "sha256:" + "a" * 64}
                )
            )

        self.assertEqual(result["error"], "Image source revision unavailable")
        self.assertEqual(result["error_type"], "ConnectError")
