"""Read a demo image pin from the Git revision Flux last applied."""

import base64
import binascii
import json
import re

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
