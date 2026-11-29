# Demo application on a local Kubernetes cluster

These manifests run the demo application and its inventory database in the
`relay-demo` namespace. Prometheus scrapes the APIs and evaluates the shared
demo alert rules. Alertmanager delivers firing and resolved notifications to
the Relay API in `relay-system`. The application exports traces through the
OpenTelemetry collector to Tempo; Grafana has a Tempo datasource.

## Build and load images into kind

Install kind and create a cluster, then run these commands from the repository root:

```sh
kind create cluster --name relay-demo
docker build -t relay-demo-gateway:dev ./demo-application/gateway
docker build -t relay-demo-checkout:dev ./demo-application/checkout
docker build -t relay-demo-inventory:dev ./demo-application/inventory
kind load docker-image relay-demo-gateway:dev relay-demo-checkout:dev relay-demo-inventory:dev --name relay-demo
```

The `:dev` tags and `IfNotPresent` pull policy are for local testing. Use
registry image digests when deploying through GitOps. The cluster pulls the
observability images from their registries.

## Create the database Secret

Check that the cluster has a default StorageClass with `kubectl get storageclass`.
Create a local `.secrets/inventory-db.env` file at the repository root with
matching values for the two keys below. The `.secrets/` directory is ignored by
Git. URL-encode any special characters in the password in `DATABASE_URL`.

```text
POSTGRES_PASSWORD=<local-password>
DATABASE_URL=postgresql+asyncpg://inventory_user:<url-encoded-local-password>@postgres:5432/inventory_db
```

```sh
kubectl apply -f deploy/demo/namespace.yaml
kubectl -n relay-demo create secret generic inventory-db --from-env-file=.secrets/inventory-db.env
```

Create `.secrets/grafana.env` with `GF_SECURITY_ADMIN_PASSWORD=<local-password>`
and add it to the cluster:

```sh
kubectl -n relay-demo create secret generic grafana-admin --from-env-file=.secrets/grafana.env
```

## Apply and check

```sh
kubectl kustomize deploy/demo
kubectl apply -k deploy/demo
kubectl -n relay-demo wait --for=condition=complete job/inventory-init --timeout=180s
kubectl -n relay-demo rollout status statefulset/postgres
kubectl -n relay-demo rollout status deployment/inventory
kubectl -n relay-demo rollout status deployment/checkout
kubectl -n relay-demo rollout status deployment/gateway
kubectl -n relay-demo rollout status deployment/prometheus
kubectl -n relay-demo rollout status deployment/alertmanager
kubectl -n relay-demo rollout status deployment/tempo
kubectl -n relay-demo rollout status deployment/otel-collector
kubectl -n relay-demo rollout status deployment/grafana
kubectl -n relay-demo port-forward service/gateway 8000:8000
```

In another terminal, send one request through the full service chain:

```sh
curl --fail-with-body -X POST http://127.0.0.1:8000/checkout \
  -H 'Content-Type: application/json' \
  -d '{"sku":"mouse","quantity":1}'
```

The `/health` probes check that each API process responds; they do not verify
its downstream dependencies. The checkout request exercises gateway, checkout,
inventory, and PostgreSQL together.

## Check Prometheus

In another terminal, forward Prometheus to a local port:

```sh
kubectl -n relay-demo port-forward service/prometheus 19090:9090
```

Open `http://127.0.0.1:19090/targets` and check that `gateway`, `checkout`,
and `inventory` are up. The alerts are on
`http://127.0.0.1:19090/alerts`. Prometheus stores one day of metrics in an
ephemeral volume; restarting its Pod loses that history. The rules come from
`demo-application/observability/alert-rules.yml`, which Compose also uses.

Deploy the Relay receiver first using [the Relay Kubernetes guide](../relay/README.md).
To check alert delivery, temporarily stop inventory and wait about one minute:

```sh
kubectl -n relay-demo scale deployment/inventory --replicas=0
kubectl -n relay-system port-forward service/relay-api 18001:8000
curl --fail-with-body http://127.0.0.1:18001/alerts
kubectl -n relay-demo scale deployment/inventory --replicas=1
kubectl -n relay-demo rollout status deployment/inventory
```

The API should show one `InventoryUnavailable` occurrence after Alertmanager
delivers the webhook. Restoring inventory produces a resolved notification.
Relay stores these alerts, but automatic GitHub issue creation is a later
milestone.

The Compose checkout failure injection also works in kind. Forward checkout
directly with `kubectl -n relay-demo port-forward service/checkout 18002:8000`,
then run this in another terminal:

```sh
for batch in 1 2 3; do
  for request in 1 2 3 4 5 6; do
    curl -sS -o /dev/null -X POST http://127.0.0.1:18002/orders \
      -H 'Content-Type: application/json' \
      -H 'x-relay-test-failure: true' \
      -d '{"sku":"mouse","quantity":1}'
  done
  sleep 16
done
```

The requests span multiple 15-second scrapes, so Prometheus can measure more
than 10 failures in two minutes. The gateway does not forward the test header.
The `HighCheckoutErrorRate` rule should fire after its 30-second hold time and
Alertmanager should deliver it to the same Relay `/alerts` endpoint.

To inspect traces, run `kubectl -n relay-demo port-forward service/grafana
13000:3000`, then open `http://127.0.0.1:13000` and sign in as `admin` with
the password from `.secrets/grafana.env`. The Tempo datasource is provisioned.
Prometheus uses ephemeral one-day storage; Tempo and Grafana use local PVCs.
