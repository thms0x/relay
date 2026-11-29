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
Groq settings in `platform/backend/.env` when an investigation is requested.
Alert delivery itself does not start an investigation automatically yet.
