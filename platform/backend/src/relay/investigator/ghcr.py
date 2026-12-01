"""Read source revision labels from the demo application's public GHCR images."""

import hashlib
import re

import httpx

REGISTRY = "https://ghcr.io"
TOKEN_REALM = f"{REGISTRY}/token"
REPOSITORIES = {
    service: f"thms0x/relay-demo-{service}"
    for service in ("gateway", "checkout", "inventory")
}
IMAGE_MANIFEST_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}
IMAGE_INDEX_TYPES = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
MANIFEST_ACCEPT = ", ".join(sorted(IMAGE_MANIFEST_TYPES | IMAGE_INDEX_TYPES))
REVISION_LABEL = "org.opencontainers.image.revision"
SHA256 = re.compile(r"sha256:[0-9a-f]{64}\Z")
GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")
MAX_METADATA_BYTES = 1024 * 1024
MAX_PLATFORMS = 8


class ImageMetadataError(ValueError):
    """The image metadata cannot establish one source revision."""


def _verified_json(response: httpx.Response, digest: str) -> dict:
    if len(response.content) > MAX_METADATA_BYTES:
        raise ImageMetadataError("Image metadata exceeds the size limit")
    if hashlib.sha256(response.content).hexdigest() != digest.removeprefix("sha256:"):
        raise ImageMetadataError("Registry content does not match the requested digest")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ImageMetadataError("Registry returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ImageMetadataError("Registry returned invalid image metadata")
    return payload


class GHCRClient:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self.client = client

    async def source_revision(self, service: str, digest: str) -> dict:
        """Return the revision label for one allowed image by immutable digest."""
        if service not in REPOSITORIES or not SHA256.fullmatch(digest):
            raise ImageMetadataError("Expected a demo service and sha256 image digest")

        repository = REPOSITORIES[service]
        if self.client is not None:
            revision = await self._lookup(self.client, repository, digest)
        else:
            async with httpx.AsyncClient(
                timeout=10.0, follow_redirects=True
            ) as client:
                revision = await self._lookup(client, repository, digest)

        return {
            "image": f"ghcr.io/{repository}@{digest}",
            "source_revision_label": revision,
            "label": REVISION_LABEL,
        }

    async def _lookup(
        self, client: httpx.AsyncClient, repository: str, digest: str
    ) -> str:
        token = None

        async def fetch(path: str, *, manifest: bool = False) -> httpx.Response:
            nonlocal token
            headers = {"Accept": MANIFEST_ACCEPT} if manifest else {}
            if token is not None:
                headers["Authorization"] = f"Bearer {token}"

            response = await client.get(f"{REGISTRY}{path}", headers=headers)
            if response.status_code == 401 and token is None:
                challenge = response.headers.get("WWW-Authenticate", "")
                scheme, _, parameters = challenge.partition(" ")
                attributes = dict(re.findall(r'([a-z]+)="([^"]*)"', parameters))
                scope = f"repository:{repository}:pull"
                if (
                    scheme.lower() != "bearer"
                    or attributes.get("realm") != TOKEN_REALM
                    or attributes.get("service") != "ghcr.io"
                    or attributes.get("scope", scope) != scope
                ):
                    raise ImageMetadataError("Unsupported registry authentication")

                token_response = await client.get(
                    TOKEN_REALM,
                    params={"service": "ghcr.io", "scope": scope},
                )
                token_response.raise_for_status()
                token = token_response.json().get("token")
                if not isinstance(token, str) or not token:
                    raise ImageMetadataError("Registry did not issue a pull token")
                headers["Authorization"] = f"Bearer {token}"
                response = await client.get(f"{REGISTRY}{path}", headers=headers)

            response.raise_for_status()
            return response

        async def read_manifest(manifest_digest: str) -> dict:
            response = await fetch(
                f"/v2/{repository}/manifests/{manifest_digest}", manifest=True
            )
            manifest = _verified_json(response, manifest_digest)
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0]
            media_type = manifest.get("mediaType", content_type)
            if content_type and media_type != content_type:
                raise ImageMetadataError("Registry manifest type does not match response")
            manifest["mediaType"] = media_type
            return manifest

        async def read_revision(manifest: dict) -> str:
            descriptor = manifest.get("config")
            config_digest = (
                descriptor.get("digest") if isinstance(descriptor, dict) else None
            )
            if not isinstance(config_digest, str) or not SHA256.fullmatch(config_digest):
                raise ImageMetadataError("Image manifest has no valid config digest")
            response = await fetch(f"/v2/{repository}/blobs/{config_digest}")
            config = _verified_json(response, config_digest)
            container_config = config.get("config")
            labels = (
                container_config.get("Labels")
                if isinstance(container_config, dict)
                else None
            )
            revision = labels.get(REVISION_LABEL) if isinstance(labels, dict) else None
            if not isinstance(revision, str) or not GIT_SHA.fullmatch(revision):
                raise ImageMetadataError("Image has no valid source revision label")
            return revision

        root = await read_manifest(digest)
        media_type = root.get("mediaType")
        if media_type in IMAGE_MANIFEST_TYPES:
            return await read_revision(root)
        if media_type not in IMAGE_INDEX_TYPES:
            raise ImageMetadataError("Unsupported image manifest type")

        entries = root.get("manifests")
        if not isinstance(entries, list):
            raise ImageMetadataError("Image index has no manifests")
        manifests = [
            item
            for item in entries
            if isinstance(item, dict)
            if item.get("mediaType") in IMAGE_MANIFEST_TYPES
            and isinstance(item.get("platform"), dict)
            and item["platform"].get("os") == "linux"
        ]
        if not manifests or len(manifests) > MAX_PLATFORMS:
            raise ImageMetadataError("Image index has no bounded Linux platforms")

        revisions = set()
        for item in manifests:
            manifest_digest = item.get("digest")
            if not isinstance(manifest_digest, str) or not SHA256.fullmatch(
                manifest_digest
            ):
                raise ImageMetadataError("Image index has an invalid manifest digest")
            revisions.add(await read_revision(await read_manifest(manifest_digest)))
        if len(revisions) != 1:
            raise ImageMetadataError("Image platforms have different source revisions")
        return revisions.pop()
