"""Capture the demo workload observed when a firing alert reaches Relay."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx

from relay.investigator.release import REPOSITORIES
from relay.investigator.flux import FluxClient

SERVICE_ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
NAMESPACE = "relay-demo"
MAX_RESPONSE_BYTES = 512 * 1024


class DeploymentEvidenceError(ValueError):
    """The Kubernetes response cannot establish a deployment snapshot."""


class DemoDeploymentClient:
    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        token: str | None = None,
    ):
        self.client = client
        self.token = token

    async def observe(self, service: str) -> dict:
        if service not in REPOSITORIES:
            raise DeploymentEvidenceError("Unknown demo service")
        token = self.token or (SERVICE_ACCOUNT / "token").read_text().strip()
        if not token:
            raise DeploymentEvidenceError("Kubernetes service account token is empty")

        if self.client is None:
            async with httpx.AsyncClient(
                base_url="https://kubernetes.default.svc",
                verify=str(SERVICE_ACCOUNT / "ca.crt"),
                timeout=3.0,
                trust_env=False,
            ) as client:
                deployment = await self._get_deployment(client, token, service)
        else:
            deployment = await self._get_deployment(self.client, token, service)

        observed_at = datetime.now(timezone.utc).isoformat()
        deployment_meta = deployment.get("metadata") or {}
        deployment_spec = deployment.get("spec") or {}
        deployment_status = deployment.get("status") or {}
        template = deployment_spec.get("template") or {}
        template_spec = template.get("spec") or {}
        desired = next(
            (
                entry.get("image")
                for entry in template_spec.get("containers") or []
                if isinstance(entry, dict) and entry.get("name") == service
            ),
            None,
        )
        if not isinstance(desired, str) or not desired:
            raise DeploymentEvidenceError("Deployment has no service image")
        return {
            "status": "observed",
            "service": service,
            "namespace": NAMESPACE,
            "observed_at": observed_at,
            "deployment": {
                "name": deployment_meta.get("name"),
                "generation": deployment_meta.get("generation"),
                "observed_generation": deployment_status.get("observedGeneration"),
                "desired_replicas": deployment_spec.get("replicas"),
                "ready_replicas": deployment_status.get("readyReplicas", 0),
                "desired_image": desired,
            },
            "scope": (
                "Deployment desired state at webhook receipt, not proof of "
                "which image served requests or what ran at alert start"
            ),
        }

    async def _get_deployment(self, client, token: str, service: str) -> dict:
        headers = {"Authorization": f"Bearer {token}"}
        return await self._get_json(
            client,
            f"/apis/apps/v1/namespaces/{NAMESPACE}/deployments/{service}",
            headers,
        )

    @staticmethod
    async def _get_json(client, path: str, headers: dict) -> dict:
        async with client.stream("GET", path, headers=headers) as response:
            response.raise_for_status()
            chunks = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES:
                    raise DeploymentEvidenceError("Kubernetes response is too large")
                chunks.append(chunk)
        try:
            result = json.loads(b"".join(chunks))
        except ValueError as exc:
            raise DeploymentEvidenceError("Kubernetes response is invalid") from exc
        if not isinstance(result, dict):
            raise DeploymentEvidenceError("Kubernetes response is invalid")
        return result


async def capture_demo_deployments(services: set[str]) -> dict[str, dict]:
    """Best-effort receipt-time observations; alert delivery must still be stored."""
    client = DemoDeploymentClient()
    async def capture_one(service: str) -> dict:
        if service not in REPOSITORIES:
            return {
                "status": "unsupported",
                "service": service,
                "observed_at": datetime.now(timezone.utc).isoformat(),
            }
        try:
            observation = await client.observe(service)
            if not isinstance(observation, dict):
                raise DeploymentEvidenceError("Deployment observation is invalid")
            return observation
        except (
            httpx.HTTPError,
            OSError,
            DeploymentEvidenceError,
            ValueError,
            TypeError,
            AttributeError,
        ) as exc:
            return {
                "status": "unavailable",
                "service": service,
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "error_type": type(exc).__name__,
            }

    names = sorted(services)
    async def capture_flux() -> dict:
        try:
            result = await asyncio.wait_for(FluxClient().get_demo_status(), timeout=3.0)
            if not isinstance(result, dict):
                raise DeploymentEvidenceError("Flux observation is invalid")
            return {
                "status": "observed",
                "observed_at": result.get("observed_at"),
                "last_applied_revision": result.get("last_applied_revision"),
                "last_attempted_revision": result.get("last_attempted_revision"),
                "source_revision": result.get("source_revision"),
                "ready": result.get("ready"),
            }
        except (
            httpx.HTTPError,
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            TimeoutError,
        ) as exc:
            return {
                "status": "unavailable",
                "error_type": type(exc).__name__,
            }

    if any(name in REPOSITORIES for name in names):
        captured = await asyncio.gather(
            *(capture_one(name) for name in names), capture_flux()
        )
        observations, flux = captured[:-1], captured[-1]
        for name, observation in zip(names, observations):
            if name in REPOSITORIES:
                observation["flux_at_receipt"] = flux
    else:
        observations = await asyncio.gather(*(capture_one(name) for name in names))
    return dict(zip(names, observations))
