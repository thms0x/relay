"""Bounded, read-only comparison of demo application source revisions."""

import json

import httpx

from relay.investigator.ghcr import GIT_SHA
from relay.investigator.release import REPOSITORIES

MAX_RESPONSE_BYTES = 1024 * 1024
MAX_RELEVANT_FILES = 20
MAX_PATCH_CHARS = 4000
MAX_COMMITS = 20


class GitInspectionError(ValueError):
    """GitHub cannot provide a complete, relevant comparison."""


class GitHubGitClient:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self.client = client

    async def compare(self, service: str, base: str, head: str) -> dict:
        """Compare image source labels for one service's code and manifest."""
        if service not in REPOSITORIES:
            raise GitInspectionError("Unknown demo service")
        if not isinstance(base, str) or not GIT_SHA.fullmatch(base):
            raise GitInspectionError("Invalid base source revision")
        if not isinstance(head, str) or not GIT_SHA.fullmatch(head):
            raise GitInspectionError("Invalid head source revision")

        if self.client is None:
            async with httpx.AsyncClient(
                base_url="https://api.github.com", timeout=10.0
            ) as client:
                payload, _ = await self._fetch(
                    client,
                    f"/repos/thms0x/relay/compare/{base}...{head}",
                    {"per_page": 100, "page": 1},
                )
        else:
            payload, _ = await self._fetch(
                self.client,
                f"/repos/thms0x/relay/compare/{base}...{head}",
                {"per_page": 100, "page": 1},
            )

        status = payload.get("status")
        if status not in ("ahead", "identical"):
            raise GitInspectionError("Source revisions are not in release order")
        base_commit = payload.get("base_commit")
        merge_base = payload.get("merge_base_commit")
        if not isinstance(base_commit, dict) or base_commit.get("sha") != base:
            raise GitInspectionError("GitHub returned a different base commit")
        if not isinstance(merge_base, dict) or merge_base.get("sha") != base:
            raise GitInspectionError("Base commit is not an ancestor of head")

        files = payload.get("files")
        if not isinstance(files, list) or len(files) >= 300:
            raise GitInspectionError("GitHub comparison file list is incomplete")
        total_commits = payload.get("total_commits")
        commits = payload.get("commits")
        if (
            not isinstance(total_commits, int)
            or isinstance(total_commits, bool)
            or total_commits < 0
            or not isinstance(commits, list)
        ):
            raise GitInspectionError("GitHub comparison metadata is invalid")
        if status == "identical" and (base != head or total_commits != 0):
            raise GitInspectionError("GitHub returned an inconsistent comparison")
        if status == "ahead" and total_commits <= len(commits):
            if (
                not commits
                or not isinstance(commits[-1], dict)
                or commits[-1].get("sha") != head
            ):
                raise GitInspectionError("GitHub returned a different head commit")

        changed_files, relevant_count = self._selected_files(service, files)

        commit_summaries = []
        for item in commits[:MAX_COMMITS]:
            if not isinstance(item, dict):
                raise GitInspectionError("GitHub comparison commit is invalid")
            sha = item.get("sha")
            if not isinstance(sha, str) or not GIT_SHA.fullmatch(sha):
                raise GitInspectionError("GitHub comparison commit SHA is invalid")
            details = item.get("commit")
            message = details.get("message") if isinstance(details, dict) else None
            commit_summaries.append(
                {
                    "sha": sha,
                    "subject": message.splitlines()[0][:200]
                    if isinstance(message, str) and message
                    else None,
                    "url": f"https://github.com/thms0x/relay/commit/{sha}",
                }
            )

        return {
            "service": service,
            "base_source_revision": base,
            "head_source_revision": head,
            "comparison_status": status,
            "compare_url": f"https://github.com/thms0x/relay/compare/{base}...{head}",
            "total_commits": total_commits,
            "commits": commit_summaries,
            "commits_truncated": total_commits > len(commit_summaries),
            "total_changed_files": len(files),
            "relevant_changed_files": relevant_count,
            "files": changed_files,
            "files_truncated": relevant_count > len(changed_files),
            "scope": f"demo-application/{service}/ and deploy/demo/{service}.yaml",
            "provenance_note": (
                "Image source labels are build claims, "
                "not proof of clean source trees."
            ),
        }

    async def inspect_commit(self, service: str, revision: str) -> dict:
        """Show this service's changes in one commit from a release comparison."""
        if service not in REPOSITORIES:
            raise GitInspectionError("Unknown demo service")
        if not isinstance(revision, str) or not GIT_SHA.fullmatch(revision):
            raise GitInspectionError("Invalid source revision")

        path = f"/repos/thms0x/relay/commits/{revision}"
        params = {"per_page": 100, "page": 1}
        if self.client is None:
            async with httpx.AsyncClient(
                base_url="https://api.github.com", timeout=10.0
            ) as client:
                payload, has_more = await self._fetch(client, path, params)
        else:
            payload, has_more = await self._fetch(self.client, path, params)

        if payload.get("sha") != revision:
            raise GitInspectionError("GitHub returned a different commit")
        files = payload.get("files")
        if not isinstance(files, list) or len(files) >= 100 or has_more:
            raise GitInspectionError("GitHub commit file list is incomplete")
        details = payload.get("commit")
        message = details.get("message") if isinstance(details, dict) else None
        parents = payload.get("parents")
        if not isinstance(parents, list):
            raise GitInspectionError("GitHub commit parents are invalid")
        changed_files, relevant_count = self._selected_files(service, files)
        return {
            "service": service,
            "source_revision": revision,
            "commit_url": f"https://github.com/thms0x/relay/commit/{revision}",
            "subject": message.splitlines()[0][:200]
            if isinstance(message, str) and message
            else None,
            "parent_count": len(parents),
            "total_changed_files": len(files),
            "relevant_changed_files": relevant_count,
            "files": changed_files,
            "files_truncated": relevant_count > len(changed_files),
            "scope": f"demo-application/{service}/ and deploy/demo/{service}.yaml",
            "provenance_note": (
                "This commit diff alone cannot establish the alert's cause."
            ),
        }

    @staticmethod
    def _selected_files(service: str, files: list) -> tuple[list[dict], int]:
        def in_scope(name: object) -> bool:
            return isinstance(name, str) and (
                name.startswith(f"demo-application/{service}/")
                or name == f"deploy/demo/{service}.yaml"
            )

        relevant = []
        for item in files:
            if not isinstance(item, dict):
                raise GitInspectionError("GitHub file entry is invalid")
            path = item.get("filename")
            if not isinstance(path, str):
                raise GitInspectionError("GitHub file path is invalid")
            if in_scope(path) or in_scope(item.get("previous_filename")):
                relevant.append(item)

        selected = []
        for item in relevant[:MAX_RELEVANT_FILES]:
            patch = item.get("patch")
            selected.append(
                {
                    "path": item["filename"],
                    "previous_path": item.get("previous_filename"),
                    "status": item.get("status"),
                    "additions": item.get("additions"),
                    "deletions": item.get("deletions"),
                    "patch": (
                        patch[:MAX_PATCH_CHARS]
                        if isinstance(patch, str)
                        else None
                    ),
                    "patch_truncated": isinstance(patch, str)
                    and len(patch) > MAX_PATCH_CHARS,
                }
            )
        return selected, len(relevant)

    @staticmethod
    async def _fetch(
        client: httpx.AsyncClient, path: str, params: dict
    ) -> tuple[dict, bool]:
        async with client.stream(
            "GET",
            path,
            params=params,
            headers={"Accept": "application/vnd.github+json"},
        ) as response:
            response.raise_for_status()
            has_more = 'rel="next"' in response.headers.get("Link", "")
            chunks = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES:
                    raise GitInspectionError("GitHub comparison response is too large")
                chunks.append(chunk)
        try:
            payload = json.loads(b"".join(chunks))
        except ValueError as exc:
            raise GitInspectionError("GitHub comparison response is invalid") from exc
        if not isinstance(payload, dict):
            raise GitInspectionError("GitHub comparison response is invalid")
        return payload, has_more
