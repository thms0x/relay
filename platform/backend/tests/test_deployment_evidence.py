import unittest
from unittest.mock import AsyncMock, patch

import httpx

from relay.alerts.deployment import (
    DemoDeploymentClient,
    DeploymentEvidenceError,
    capture_demo_deployments,
)


def deployment_response(request):
    assert request.url.path == "/apis/apps/v1/namespaces/relay-demo/deployments/checkout"
    return httpx.Response(
        200,
        json={
            "metadata": {"name": "checkout", "generation": 3},
            "spec": {
                "replicas": 2,
                "template": {
                    "spec": {
                        "containers": [{"name": "checkout", "image": "new-image"}]
                    }
                },
            },
            "status": {"observedGeneration": 3, "readyReplicas": 1},
        },
    )


class DeploymentEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_observes_desired_image_with_one_deployment_get(self):
        requests = []

        def respond(request):
            requests.append(request)
            return deployment_response(request)

        async with httpx.AsyncClient(
            base_url="https://kubernetes.default.svc",
            transport=httpx.MockTransport(respond),
        ) as client:
            result = await DemoDeploymentClient(client, token="test").observe(
                "checkout"
            )

        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].headers["Authorization"], "Bearer test")
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["deployment"]["desired_image"], "new-image")
        self.assertEqual(result["deployment"]["ready_replicas"], 1)
        self.assertNotIn("pods", result)

    async def test_missing_service_image_is_unavailable(self):
        def respond(request):
            payload = deployment_response(request).json()
            payload["spec"]["template"]["spec"]["containers"] = []
            return httpx.Response(200, json=payload)

        async with httpx.AsyncClient(
            base_url="https://kubernetes.default.svc",
            transport=httpx.MockTransport(respond),
        ) as client:
            with self.assertRaises(DeploymentEvidenceError):
                await DemoDeploymentClient(client, token="test").observe("checkout")

    async def test_capture_is_best_effort_and_unknown_service_is_unsupported(self):
        with (
            patch("relay.alerts.deployment.DemoDeploymentClient") as client_class,
            patch("relay.alerts.deployment.FluxClient") as flux_class,
        ):
            client_class.return_value.observe = AsyncMock(
                side_effect=DeploymentEvidenceError("unavailable")
            )
            flux_class.return_value.get_demo_status = AsyncMock(
                side_effect=OSError("unavailable")
            )
            result = await capture_demo_deployments({"checkout", "not-demo"})

        self.assertEqual(result["checkout"]["status"], "unavailable")
        self.assertEqual(result["checkout"]["error_type"], "DeploymentEvidenceError")
        self.assertEqual(result["checkout"]["flux_at_receipt"]["status"], "unavailable")
        self.assertEqual(result["not-demo"]["status"], "unsupported")
        client_class.return_value.observe.assert_awaited_once_with("checkout")

    async def test_flux_status_is_saved_with_successful_deployment_snapshot(self):
        observation = {
            "status": "observed",
            "service": "checkout",
            "deployment": {"desired_image": "new-image"},
        }
        with (
            patch("relay.alerts.deployment.DemoDeploymentClient") as client_class,
            patch("relay.alerts.deployment.FluxClient") as flux_class,
        ):
            client_class.return_value.observe = AsyncMock(return_value=observation)
            flux_class.return_value.get_demo_status = AsyncMock(
                return_value={
                    "observed_at": "2026-11-15T10:00:06+00:00",
                    "last_applied_revision": "main@sha1:" + "a" * 40,
                    "last_attempted_revision": "main@sha1:" + "a" * 40,
                    "source_revision": "main@sha1:" + "a" * 40,
                    "ready": {"status": "True"},
                    "history": [],
                }
            )
            result = await capture_demo_deployments({"checkout"})

        self.assertEqual(
            result["checkout"]["flux_at_receipt"]["last_applied_revision"],
            "main@sha1:" + "a" * 40,
        )
        self.assertNotIn("history", result["checkout"]["flux_at_receipt"])


if __name__ == "__main__":
    unittest.main()
