"""Read a demo image pin from the Git revision Flux last applied."""

import base64
import binascii
import json
import re
from datetime import datetime, timedelta, timezone

import httpx
import yaml

REPOSITORIES = {
    "gateway": "ghcr.io/thms0x/relay-demo-gateway",
    "checkout": "ghcr.io/thms0x/relay-demo-checkout",
    "inventory": "ghcr.io/thms0x/relay-demo-inventory",
}
APPLIED_REVISION = re.compile(r"main@sha1:([0-9a-f]{40})\Z")
MAX_MANIFEST_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 128 * 1024
MAX_HISTORY_ENTRIES = 5
RELEASE_SETTLE = timedelta(minutes=7)
RELEASE_SAMPLE = timedelta(minutes=30)
MIN_RELEASE_SAMPLE = timedelta(minutes=5)


class ReleaseLookupError(ValueError):
    """The applied revision or its demo manifest cannot identify one image."""


class GitHubManifestClient:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self.client = client

    async def image_at_revision(self, service: str, applied_revision: str) -> dict:
        repository = REPOSITORIES.get(service)
        if repository is None:
            raise ReleaseLookupError("Unknown demo service")

        match = (
            APPLIED_REVISION.fullmatch(applied_revision)
            if isinstance(applied_revision, str)
            else None
        )
        if match is None:
            raise ReleaseLookupError("Flux has no supported applied Git revision")

        commit = match.group(1)
        path = f"deploy/demo/{service}.yaml"
        if self.client is None:
            async with httpx.AsyncClient(
                base_url="https://api.github.com", timeout=5.0
            ) as client:
                content = await self._fetch(client, path, commit)
        else:
            content = await self._fetch(self.client, path, commit)

        image = self._extract_image(content, service, repository)
        return {
            "service": service,
            "applied_revision": applied_revision,
            "manifest_commit": commit,
            "manifest_path": path,
            "manifest_url": f"https://github.com/thms0x/relay/blob/{commit}/{path}",
            "image": image,
            "digest": image.split("@", 1)[1],
        }

    async def _fetch(self, client: httpx.AsyncClient, path: str, commit: str) -> bytes:
        async with client.stream(
            "GET",
            f"/repos/thms0x/relay/contents/{path}",
            params={"ref": commit},
            headers={"Accept": "application/vnd.github+json"},
        ) as response:
            response.raise_for_status()
            chunks = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES:
                    raise ReleaseLookupError("GitHub manifest response is too large")
                chunks.append(chunk)

        try:
            payload = json.loads(b"".join(chunks))
        except ValueError as exc:
            raise ReleaseLookupError("GitHub manifest response is invalid") from exc

        if not isinstance(payload, dict) or payload.get("type") != "file":
            raise ReleaseLookupError("GitHub did not return a file")
        if payload.get("path") != path or payload.get("encoding") != "base64":
            raise ReleaseLookupError("GitHub returned unexpected manifest content")

        declared_size = payload.get("size")
        encoded = payload.get("content")
        if (
            not isinstance(declared_size, int)
            or isinstance(declared_size, bool)
            or declared_size > MAX_MANIFEST_BYTES
            or declared_size < 0
            or not isinstance(encoded, str)
        ):
            raise ReleaseLookupError("GitHub manifest content is invalid or too large")

        try:
            content = base64.b64decode(encoded.replace("\n", ""), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ReleaseLookupError("GitHub manifest encoding is invalid") from exc
        if len(content) != declared_size:
            raise ReleaseLookupError("GitHub manifest size does not match content")
        return content

    @staticmethod
    def _extract_image(content: bytes, service: str, repository: str) -> str:
        try:
            documents = list(yaml.safe_load_all(content.decode("utf-8")))
        except (UnicodeError, yaml.YAMLError) as exc:
            raise ReleaseLookupError("Demo manifest YAML is invalid") from exc

        deployments = [
            item
            for item in documents
            if isinstance(item, dict)
            and item.get("kind") == "Deployment"
            and isinstance(item.get("metadata"), dict)
            and item["metadata"].get("name") == service
        ]
        if len(deployments) != 1:
            raise ReleaseLookupError("Demo manifest has no unique service Deployment")

        try:
            containers = deployments[0]["spec"]["template"]["spec"]["containers"]
        except (KeyError, TypeError) as exc:
            raise ReleaseLookupError("Demo Deployment has no containers") from exc
        if not isinstance(containers, list):
            raise ReleaseLookupError("Demo Deployment containers are invalid")
        images = [
            item.get("image")
            for item in containers
            if isinstance(item, dict) and item.get("name") == service
        ]
        if len(images) != 1 or not isinstance(images[0], str):
            raise ReleaseLookupError("Demo Deployment has no unique service image")

        image = images[0]
        if not re.fullmatch(re.escape(repository) + r"@sha256:[0-9a-f]{64}", image):
            raise ReleaseLookupError("Demo image is not pinned to its expected digest")
        return image


async def recent_applied_images(
    service: str, flux_status: dict, reader: GitHubManifestClient
) -> dict:
    """Resolve the current and recent successful Flux revisions to image pins."""
    applied_revision = flux_status.get("last_applied_revision")
    current = await reader.image_at_revision(service, applied_revision)
    history = flux_status.get("history") or []
    if not isinstance(history, list):
        history = []

    successful = [
        item
        for item in history[:MAX_HISTORY_ENTRIES]
        if isinstance(item, dict)
        and item.get("lastReconciledStatus") == "ReconciliationSucceeded"
    ]
    successful.sort(
        key=lambda item: (
            item.get("firstReconciled")
            if isinstance(item.get("firstReconciled"), str)
            else ""
        ),
        reverse=True,
    )

    previous = []
    seen = {applied_revision}
    for item in successful:
        metadata = item.get("metadata")
        revision = metadata.get("revision") if isinstance(metadata, dict) else None
        if not isinstance(revision, str) or not APPLIED_REVISION.fullmatch(revision):
            continue
        if revision in seen:
            continue
        seen.add(revision)

        candidate = {
            "applied_revision": revision,
            "flux_revision_first_reconciled": item.get("firstReconciled"),
            "flux_revision_last_reconciled": item.get("lastReconciled"),
        }
        try:
            image = await reader.image_at_revision(service, revision)
        except (httpx.HTTPError, ReleaseLookupError) as exc:
            candidate["lookup_error"] = type(exc).__name__
        else:
            candidate.update(image)
            candidate["image_changed_from_current"] = (
                image["digest"] != current["digest"]
            )
        previous.append(candidate)

    return {
        "service": service,
        "flux_observed_at": flux_status.get("observed_at"),
        "current": current,
        "previous_successful_reconciliations": previous,
        "flux_history_entries_considered": min(len(history), MAX_HISTORY_ENTRIES),
        "flux_history_at_limit": len(history) >= MAX_HISTORY_ENTRIES,
        "history_scope": "Recent Flux reconciliation snapshots only; not a complete release history or health check",
    }


def historical_release_window(service: str, revision: str, flux_status: dict) -> dict:
    """Bound telemetry to a prior successful Flux revision's early lifetime."""
    if service not in REPOSITORIES:
        raise ReleaseLookupError("Unknown demo service")
    if not isinstance(revision, str) or not APPLIED_REVISION.fullmatch(revision):
        raise ReleaseLookupError("Invalid GitOps revision")
    if revision == flux_status.get("last_applied_revision"):
        raise ReleaseLookupError("Use incident tools for the current revision")

    snapshots = []
    history = flux_status.get("history") or []
    if not isinstance(history, list):
        history = []
    for item in history[:MAX_HISTORY_ENTRIES]:
        if not isinstance(item, dict):
            continue
        if item.get("lastReconciledStatus") != "ReconciliationSucceeded":
            continue
        metadata = item.get("metadata")
        candidate = metadata.get("revision") if isinstance(metadata, dict) else None
        first = item.get("firstReconciled")
        if not isinstance(candidate, str) or not APPLIED_REVISION.fullmatch(candidate):
            continue
        if not isinstance(first, str):
            continue
        try:
            started = datetime.fromisoformat(first.replace("Z", "+00:00"))
        except ValueError:
            continue
        if started.tzinfo is None:
            continue
        snapshots.append((candidate, started.astimezone(timezone.utc)))

    matching = [started for candidate, started in snapshots if candidate == revision]
    if len(matching) != 1:
        raise ReleaseLookupError("Revision is absent from successful Flux history")

    first_reconciled = matching[0]
    later = [started for _, started in snapshots if started > first_reconciled]
    if not later:
        raise ReleaseLookupError("No later successful revision bounds this release")

    start = first_reconciled + RELEASE_SETTLE
    end = min(first_reconciled + RELEASE_SETTLE + RELEASE_SAMPLE, min(later))
    if end - start < MIN_RELEASE_SAMPLE:
        raise ReleaseLookupError("Release interval is too short to sample")

    return {
        "service": service,
        "applied_revision": revision,
        "flux_observed_at": flux_status.get("observed_at"),
        "flux_revision_first_reconciled": first_reconciled.isoformat(),
        "window_start": start,
        "window_end": end,
    }
