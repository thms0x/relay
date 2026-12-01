# Relay webhook receiver in kind

This local deployment runs Relay's API, investigation worker, and a separate
PostgreSQL database in the `relay-system` namespace. Alertmanager in
`relay-demo` sends webhooks to
`relay-api.relay-system.svc.cluster.local:8000`. It uses a fresh database;
existing alerts in the Compose database are not copied into it.

From the repository root, build and load the backend image:

```sh
docker build -t relay-backend:dev ./platform/backend
kind load docker-image relay-backend:dev --name relay-demo
```

Create `.secrets/relay-db.env` with matching values for these keys. The
directory is ignored by Git. URL-encode special password characters in the
database URL.

```text
POSTGRES_PASSWORD=<local-password>
DATABASE_URL=postgresql+asyncpg://relay_user:<url-encoded-local-password>@relay-postgres:5432/relay_db
```

Apply and verify:

```sh
kubectl apply -f deploy/relay/namespace.yaml
kubectl -n relay-system create secret generic relay-db --from-env-file=.secrets/relay-db.env
kubectl -n relay-system create secret generic relay-agent --from-env-file=platform/backend/.env
kubectl apply -k deploy/relay
kubectl -n relay-system wait --for=condition=complete job/relay-init --timeout=180s
kubectl -n relay-system rollout status deployment/relay-api
kubectl -n relay-system rollout status deployment/relay-worker
kubectl -n relay-system port-forward service/relay-api 18001:8000
```

The receiver is ready when `http://127.0.0.1:18001/health` responds. Then
apply `deploy/demo` and follow its alert delivery check. The API and worker use
the Kubernetes Prometheus and Tempo Services. The worker needs the existing
Groq settings in `platform/backend/.env`. A new firing alert queues one
investigation in PostgreSQL; the worker starts it after the webhook commits.
Duplicate and resolved notifications do not queue another run. Check
`GET /investigations` for the queued or completed run.

For firing alerts, the API reads the demo Deployment's desired image and status
using its `relay-api` ServiceAccount. The namespace-scoped read-only Role and
RoleBinding are included in `deploy/demo`, so deploy or reconcile those
manifests before testing alert delivery. Check the permissions with:

```sh
kubectl apply -f deploy/flux/relay-reader-rbac.yaml
kubectl auth can-i get deployments.apps/checkout -n relay-demo --as=system:serviceaccount:relay-system:relay-api
kubectl auth can-i get kustomizations.kustomize.toolkit.fluxcd.io/relay-demo -n flux-system --as=system:serviceaccount:relay-system:relay-api
```

An existing Relay PostgreSQL database needs migration 003 before the new API
image starts. Back up the database and stop the API and worker, then apply the
migration once from the repository root:

```sh
kubectl -n relay-system scale deployment/relay-api deployment/relay-worker --replicas=0
kubectl -n relay-system exec -i statefulset/relay-postgres -- psql -U relay_user -d relay_db -v ON_ERROR_STOP=1 < platform/backend/migrations/003_alert_deployment_evidence.sql
```

Then rebuild and load `relay-backend:dev` as above and apply `deploy/relay`.
Fresh databases created by `relay-init` already have the column. Check a
firing alert's `GET /alerts/{id}/events` response for
`deployment_evidence.status=observed` and its `observed_at` timestamp. A
`status=unavailable` observation records the capture failure without losing
the alert; `status=unsupported` means the alert service is outside the three
demo Deployments. The nested `flux_at_receipt` entry records Flux status from
the same webhook pass when Flux is available. The desired image does not prove
which image served requests during a rollout.
