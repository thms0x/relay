import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from relay.investigator.git import GitHubGitClient, GitInspectionError
from relay.investigator.tools import (
    compare_demo_release_source,
    inspect_demo_source_commit,
)

BASE = "a" * 40
HEAD = "b" * 40
OLD_DIGEST = "sha256:" + "1" * 64
NEW_DIGEST = "sha256:" + "2" * 64


def comparison(files=None, **changes):
    payload = {
        "status": "ahead",
        "base_commit": {"sha": BASE},
        "merge_base_commit": {"sha": BASE},
        "total_commits": 1,
        "commits": [{"sha": HEAD, "commit": {"message": "Change checkout\nMore"}}],
        "files": files if files is not None else [],
    }
    payload.update(changes)
    return payload


class GitInspectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_compares_exact_revisions_and_limits_output_to_service(self):
        requests = []
        files = [
            {
                "filename": "demo-application/checkout/src/checkout/service.py",
                "status": "modified",
                "additions": 2,
                "deletions": 1,
                "patch": "@@ -1 +1 @@\n-old\n+new",
            },
            {
                "filename": "deploy/demo/checkout.yaml",
                "status": "modified",
                "patch": "@@ image @@",
            },
            {
                "filename": "demo-application/inventory/src/inventory/main.py",
                "status": "modified",
                "patch": "secret-noise",
            },
        ]

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json=comparison(files))

        async with httpx.AsyncClient(
            base_url="https://api.github.com", transport=httpx.MockTransport(respond)
        ) as client:
            result = await GitHubGitClient(client).compare("checkout", BASE, HEAD)

        self.assertEqual(len(requests), 1)
        self.assertEqual(
            requests[0].url.path, f"/repos/thms0x/relay/compare/{BASE}...{HEAD}"
        )
        self.assertEqual(result["total_changed_files"], 3)
        self.assertEqual(result["relevant_changed_files"], 2)
        self.assertEqual(len(result["files"]), 2)
        self.assertNotIn("secret-noise", json.dumps(result))
        self.assertEqual(result["commits"][0]["subject"], "Change checkout")

    async def test_rejects_bad_inputs_before_network(self):
        def respond(request):
            self.fail(f"Unexpected network request: {request.url}")

        async with httpx.AsyncClient(
            base_url="https://api.github.com", transport=httpx.MockTransport(respond)
        ) as client:
            reader = GitHubGitClient(client)
            for service, base, head in (
                ("other", BASE, HEAD),
                ("checkout", "main", HEAD),
                ("checkout", BASE, "b" * 39),
            ):
                with self.subTest(service=service, base=base, head=head):
                    with self.assertRaises(GitInspectionError):
                        await reader.compare(service, base, head)

    async def test_rejects_out_of_order_or_incomplete_comparison(self):
        for payload in (
            comparison(status="diverged"),
            comparison(merge_base_commit={"sha": "c" * 40}),
            comparison(files=[{"filename": "other"}] * 300),
            comparison(commits=[{"sha": "c" * 40}]),
        ):
            with self.subTest(status=payload["status"], files=len(payload["files"])):
                async with httpx.AsyncClient(
                    base_url="https://api.github.com",
                    transport=httpx.MockTransport(
                        lambda request: httpx.Response(200, json=payload)
                    ),
                ) as client:
                    with self.assertRaises(GitInspectionError):
                        await GitHubGitClient(client).compare("checkout", BASE, HEAD)

    async def test_marks_truncated_and_missing_patches(self):
        files = [
            {
                "filename": "demo-application/checkout/src/checkout/service.py",
                "status": "modified",
                "patch": "x" * 5000,
            },
            {
                "filename": "demo-application/checkout/Dockerfile",
                "status": "modified",
            },
        ]
        async with httpx.AsyncClient(
            base_url="https://api.github.com",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json=comparison(files))
            ),
        ) as client:
            result = await GitHubGitClient(client).compare("checkout", BASE, HEAD)

        self.assertEqual(len(result["files"][0]["patch"]), 4000)
        self.assertTrue(result["files"][0]["patch_truncated"])
        self.assertIsNone(result["files"][1]["patch"])

    async def test_tool_resolves_image_labels_and_returns_comparison(self):
        with (
            patch("relay.investigator.tools.GHCRClient") as registry_class,
            patch("relay.investigator.tools.GitHubGitClient") as compare_class,
        ):
            registry_class.return_value.source_revision = AsyncMock(
                side_effect=[
                    {"image": "old-image", "source_revision_label": BASE},
                    {"image": "new-image", "source_revision_label": HEAD},
                ]
            )
            compare_class.return_value.compare = AsyncMock(return_value={"files": []})
            result = json.loads(
                await compare_demo_release_source.ainvoke(
                    {
                        "service": "checkout",
                        "previous_digest": OLD_DIGEST,
                        "current_digest": NEW_DIGEST,
                    }
                )
            )
            compare_class.return_value.compare.assert_awaited_once_with(
                "checkout", BASE, HEAD
            )

        self.assertEqual(result["previous_image"], "old-image")
        self.assertEqual(result["current_image"], "new-image")

    async def test_inspects_one_commit_and_filters_other_services(self):
        payload = {
            "sha": HEAD,
            "commit": {"message": "Faulty checkout change\nExplanation"},
            "parents": [{"sha": BASE}],
            "files": [
                {
                    "filename": "demo-application/checkout/src/checkout/service.py",
                    "status": "modified",
                    "patch": "@@ -1 +1 @@\n-old\n+new",
                },
                {
                    "filename": "demo-application/inventory/Dockerfile",
                    "status": "modified",
                    "patch": "unrelated",
                },
            ],
        }
        async with httpx.AsyncClient(
            base_url="https://api.github.com",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json=payload)
            ),
        ) as client:
            result = await GitHubGitClient(client).inspect_commit("checkout", HEAD)

        self.assertEqual(result["subject"], "Faulty checkout change")
        self.assertEqual(result["parent_count"], 1)
        self.assertEqual(result["relevant_changed_files"], 1)
        self.assertNotIn("unrelated", json.dumps(result))

    async def test_rejects_paginated_commit_file_list(self):
        payload = {
            "sha": HEAD,
            "commit": {"message": "Large change"},
            "parents": [{"sha": BASE}],
            "files": [],
        }
        async with httpx.AsyncClient(
            base_url="https://api.github.com",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    json=payload,
                    headers={"Link": '<https://api.github.com/next>; rel="next"'},
                )
            ),
        ) as client:
            with self.assertRaises(GitInspectionError):
                await GitHubGitClient(client).inspect_commit("checkout", HEAD)

    async def test_commit_tool_returns_bounded_result(self):
        with patch("relay.investigator.tools.GitHubGitClient") as git_class:
            git_class.return_value.inspect_commit = AsyncMock(
                return_value={"source_revision": HEAD, "files": []}
            )
            result = json.loads(
                await inspect_demo_source_commit.ainvoke(
                    {"service": "checkout", "source_revision": HEAD}
                )
            )
            git_class.return_value.inspect_commit.assert_awaited_once_with(
                "checkout", HEAD
            )

        self.assertEqual(result["source_revision"], HEAD)


if __name__ == "__main__":
    unittest.main()
