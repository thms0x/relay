from datetime import datetime, timezone
from pathlib import Path

import httpx

SERVICE_ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")


class FluxClient:
    def __init__(self, base_url: str = "https://kubernetes.default.svc"):
        self.base_url = base_url

    async def _get(self, path: str) -> dict:
        token = (SERVICE_ACCOUNT / "token").read_text().strip()

        async with httpx.AsyncClient(
            base_url=self.base_url,
            verify=str(SERVICE_ACCOUNT / "ca.crt"),
            timeout=5.0,
            trust_env=False,
        ) as client:
            response = await client.get(
                path,
                headers={"Authorization": f"Bearer {token}"},
            )
            response.raise_for_status()
            return response.json()

    async def get_demo_status(self) -> dict:
        kustomization = await self._get(
            "/apis/kustomize.toolkit.fluxcd.io/v1/"
            "namespaces/flux-system/kustomizations/relay-demo"
        )
        source = await self._get(
            "/apis/source.toolkit.fluxcd.io/v1/"
            "namespaces/flux-system/gitrepositories/relay"
        )

        status = kustomization.get("status", {})
        source_status = source.get("status", {})
        ready = next(
            (
                condition
                for condition in status.get("conditions", [])
                if condition.get("type") == "Ready"
            ),
            None,
        )

        return {
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "last_applied_revision": status.get("lastAppliedRevision"),
            "last_attempted_revision": status.get("lastAttemptedRevision"),
            "source_revision": source_status.get("artifact", {}).get("revision"),
            "ready": ready,
            "history": status.get("history", [])[:5],
        }
