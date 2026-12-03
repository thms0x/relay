# Relay

Relay is an AI-assisted incident investigation platform for a GitOps-managed
Kubernetes demo. When Prometheus detects a failure, Alertmanager notifies Relay.
Relay saves the alert and a deployment observation, starts a LangGraph
investigation, and presents an evidence-backed report in its web UI.

The demo runs a gateway, checkout service, and inventory service. A deliberately
faulty checkout release can trigger the full alert-to-report path without
manually creating an incident.

## How it works

```mermaid
flowchart TB
    subgraph release["Release and demo workload"]
        direction LR
        github["GitHub<br/>source + manifests"] --> flux["Flux"]
        ghcr["GHCR<br/>images"] --> demo["Gateway · Checkout · Inventory"]
        flux -->|reconcile| demo
    end

    subgraph observability["Observability"]
        direction LR
        prometheus["Prometheus<br/>metrics + alert rules"] --> alertmanager["Alertmanager"]
        tempo["Tempo<br/>traces"]
    end

    subgraph relay["Relay platform"]
        direction LR
        ui["Web UI"] -->|HTTP| api["FastAPI API"]
        api <--> db[("PostgreSQL<br/>alerts · runs · evidence")]
        worker["LangGraph worker"] <--> db
    end

    demo -->|metrics| prometheus
    demo -->|traces| tempo
    alertmanager -->|webhook| api
    api -.->|deployment snapshot| demo
    api -.->|Flux status| flux
    worker -.->|metrics| prometheus
    worker -.->|traces| tempo
    worker -.->|release history| flux
    worker -.->|image revision| ghcr
    worker -.->|source diff| github
```

Solid arrows show deployment, telemetry, and stored application data. Dashed
arrows show read-only evidence collection during an investigation.

The worker compares telemetry with release evidence from Flux, Kubernetes,
image metadata, and Git. It treats a code change as a possible cause until the
observations support it. Investigations run in the background; reports and each
tool result are retained in PostgreSQL.

**Current scope:** Relay automatically creates an investigation for a new firing
alert and produces a report. GitHub issue creation, rollback pull requests, and
automatic recovery are planned work. Today, a rollback requires a person to
change the pinned image digest in Git.

## Kubernetes deployment

The local Kubernetes setup uses [kind](https://kind.sigs.k8s.io/). The demo
application and Relay live in this repository but run in separate namespaces:

| Namespace | What runs there | How it is deployed |
| --- | --- | --- |
| `relay-demo` | Gateway, checkout, inventory, inventory PostgreSQL, Prometheus, Alertmanager, OpenTelemetry Collector, Tempo, and Grafana | Flux reconciles [`deploy/demo/`](deploy/demo/) from `main`; demo images are pinned to public GHCR digests. |
| `relay-system` | Relay FastAPI API, LangGraph worker, and Relay PostgreSQL | [`deploy/relay/`](deploy/relay/) is applied with Kustomize; the locally built backend image is loaded into kind. |
| `flux-system` | Flux controllers, the Git source, the demo Kustomization, and read-only access for Relay | [`deploy/flux/`](deploy/flux/) points Flux at this repository's `main` branch. |

For a new cluster, create kind using the [demo Kubernetes
guide](deploy/demo/README.md#pull-the-published-images-into-kind). Then deploy
the API, worker, database, and credentials with the [Relay Kubernetes
guide](deploy/relay/README.md). Return to the demo guide for the instrumented
services, Flux setup, and a repeatable checkout alert test. The browser UI can
run locally against the Kubernetes API using the [frontend
guide](platform/frontend/README.md#run-locally-without-docker).
Keep `kubectl -n relay-system port-forward service/relay-api 8001:8000`
running while using the local frontend; its development proxy targets port
`8001` by default.

## Demo scenario

Publish a checkout image with a deliberate error and update its pinned digest
in Git. Flux applies the release; normal checkout requests then trigger the
Prometheus alert. Alertmanager delivers the webhook, and Relay automatically
queues an investigation. The report can connect the error spike to the release
and inspect the source diff when the evidence is available. To verify recovery,
restore the prior digest in Git and confirm that checkout requests succeed; an
alert resolving after traffic stops is not itself proof of recovery.

## Run with Docker Compose

1. Follow the [backend setup](platform/backend/README.md#docker) to configure model credentials and the shared Docker network.
2. Start the telemetry and demo stack: `docker compose -f demo-application/compose.yaml up --build -d`.
3. Start the API and worker: `docker compose -f platform/backend/compose.yaml up --build -d`. Initialize a new database with `docker compose -f platform/backend/compose.yaml exec backend python -m relay.init_db`; existing databases require the [versioned migrations](platform/backend/README.md#existing-databases).
4. Follow the [frontend setup](platform/frontend/README.md#run-with-docker) and open `http://127.0.0.1:8080`.

## Further reading

- [Backend architecture and API](platform/backend/README.md): alert ingestion, persistent worker runs, LangGraph tools, evidence, and migrations.
- [Frontend architecture](platform/frontend/README.md): investigation progress, reports, and saved evidence.
- [Demo Kubernetes guide](deploy/demo/README.md): services, observability, GitOps, and alert tests.
- [Relay Kubernetes guide](deploy/relay/README.md): API and worker deployment, credentials, and permissions.

## Existing installations

Relay was previously called SentinelOps. The rename preserves API routes and stored data. Legacy physical PostgreSQL and Docker resource names remain as compatibility defaults. Read the [upgrade notes](platform/backend/README.md#upgrading-from-sentinelops) before recreating services or changing resource names. The GitHub repository URL can remain unchanged while the application uses Relay branding.
