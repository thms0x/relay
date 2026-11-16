# Relay

Relay connects monitoring alerts with saved AI investigations, reports, and the metrics and traces behind each finding.

- **Alerts:** Alertmanager occurrences and their delivery history.
- **Investigations:** reusable cases linking relevant alerts within a shared observation window.
- **Evidence:** persisted metrics, traces, tool results, and reports for each agent run.

The application consists of a React frontend, a FastAPI backend, a PostgreSQL database, and an investigation worker. The demo application supplies instrumented services, Prometheus, Tempo, and Alertmanager.

## Run locally

1. Follow the [backend setup](platform/backend/README.md#docker) to configure model credentials and the shared Docker network.
2. Start the telemetry/demo stack with `docker compose -f demo-application/compose.yaml up --build -d`.
3. Start the backend and worker with `docker compose -f platform/backend/compose.yaml up --build -d`. Initialize a new database with `docker compose -f platform/backend/compose.yaml exec backend python -m relay.init_db`; existing databases require the [versioned migrations](platform/backend/README.md#existing-databases).
4. Follow the [frontend setup](platform/frontend/README.md) and open `http://127.0.0.1:8080`.

## Existing installations

Relay was previously called SentinelOps. The rename preserves API routes and stored data. Legacy physical PostgreSQL and Docker resource names remain as compatibility defaults. Read the [upgrade notes](platform/backend/README.md#upgrading-from-sentinelops) before recreating services or changing resource names. The GitHub repository URL can remain unchanged while the application uses Relay branding.
