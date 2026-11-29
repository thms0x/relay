# Demo application on a local Kubernetes cluster

These manifests run the demo application and its inventory database in the
`relay-demo` namespace. They use local `:dev` images and disable trace export
until an OpenTelemetry collector is reachable from the cluster. Prometheus
scrapes the three APIs and evaluates the shared demo alert rules. Alertmanager
is not deployed here yet, so firing alerts do not open issues.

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
registry image digests when deploying through GitOps.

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
