# Relay backend

## Architecture

Relay has two application processes sharing PostgreSQL: FastAPI accepts requests and saves queued runs; the worker claims and executes them. The frontend reads the stored progress and results. See the [frontend architecture and flows](../frontend/README.md#architecture) for the browser side.

```mermaid
flowchart TD
    browser["Frontend / API client"] --> api
    alertmanager["Alertmanager"] -->|"Webhook"| api
    subgraph apiProcess["API process"]
        api["FastAPI: relay.main.app<br/>Alert and investigation routers/services"]
    end
    api -->|"Save alerts, queue runs, read results"| db[("PostgreSQL<br/>Alerts, cases, runs, evidence")]
    subgraph workerProcess["Worker process"]
        worker["worker.main() → process_one()"]
        worker --> investigate["investigator.service.investigate()"]
        investigate --> agent["build_agent().ainvoke()<br/>LangGraph + ChatGroq"]
    end
    worker -->|"claim_run() / RunStore<br/>Claim jobs and save progress/results"| db
    investigate --> prometheus["Prometheus: rules and metrics"]
    investigate --> tempo["Tempo: traces"]
    agent --> prometheus
    agent --> tempo
    agent --> groq["Groq model API"]
```

[`main.py`](src/relay/main.py) registers the alert and investigation routers. FastAPI injects an `AsyncSession` through [`get_db()`](src/relay/database.py). Alert writes use a repository; investigation services and read handlers use SQLAlchemy directly. The table definitions are in [`models.py`](src/relay/models.py): `alerts` and `alert_events` retain occurrences and delivery history; `investigations` and `investigation_alerts` retain cases and their alert links; `investigation_runs` stores queued work and results; `investigation_evidence` stores collection steps. A case links existing alerts, has many runs, and each run has its own evidence.

### Receiving alerts

[`receive_alert()`](src/relay/alerts/router.py) captures the affected demo Deployment's desired image, generation, and ready replica count when a firing webhook arrives, then saves them with the alert delivery event in a transaction. It also reads the current Flux release status during the same webhook pass. These reads are not atomic; each has its own observation time. The desired image does not establish which image served requests during a rollout. Capture failures are stored as unavailable evidence and do not reject the alert. The observation is taken at webhook receipt, which can be later than `alert.started_at`. A newly opened firing alert also creates one investigation and queues its first run in the same database transaction. Duplicate and resolved deliveries do not queue another run.

```mermaid
flowchart TD
    hook["POST /webhooks/alertmanager"] --> validate["FastAPI validates AlertManagerWebhook<br/>Depends(get_db) supplies session"]
    validate --> receive["receive_alert()<br/>Begin transaction; sort batch for lock ordering"]
    receive --> process["For each delivery:<br/>AlertService.process_alert()"]
    process --> insert["AlertRepository.insert_if_absent()<br/>Occurrence key: fingerprint + started_at"]
    insert --> exists{"Occurrence already exists?"}
    exists -->|"Yes"| lock["get_occurrence_for_update()"]
    exists -->|"No"| opened["Use newly inserted occurrence"]
    lock --> lifecycle["Apply firing/resolved lifecycle rules<br/>Classify duplicate or stale delivery"]
    opened --> lifecycle
    lifecycle --> event["AlertRepository.add_event()<br/>Retain delivery and outcome"]
    event --> newFiring{"New firing occurrence?"}
    newFiring -->|"Yes"| queue["InvestigationService.create()<br/>Queue one run with alert evidence"]
    queue --> commit["After all deliveries: commit transaction"]
    newFiring -->|"No"| commit
    commit --> reply["Return created count and firing alerts<br/>in original payload order"]
```

[`AlertService.process_alert()`](src/relay/alerts/service.py) ensures a resolved occurrence cannot be reopened by a stale firing delivery. [`AlertRepository`](src/relay/alerts/repository.py) handles inserts, row locks, updates, and event persistence. `GET /alerts` follows `list_alerts()` → `AlertService.list_alerts()` → `AlertRepository.list_alerts()`; investigation list reads follow the separate flow below.

### From the router to a queued run

The investigation router uses `APIRouter(prefix="/investigations")`. Thus `@router.post("")` registers `POST /investigations`, and `@router.get("")` registers `GET /investigations`. The decorator registers the handler; the calls inside that handler perform the work.

```mermaid
sequenceDiagram
    participant Client
    participant Router as investigations/router.py
    participant Service as InvestigationService
    participant DB as PostgreSQL
    participant Worker as Separate worker process

    Client->>Router: POST /investigations + payload + Idempotency-Key
    Note over Router: create() handler receives validated payload and get_db session
    Router->>DB: Begin transaction
    Router->>Service: create(payload, request_key)
    Service->>DB: Lock request key and check alerts/idempotency
    Service->>DB: Insert case and investigation_alerts links
    Service->>Service: queue_run(record, alerts, request_key)
    Service->>DB: Insert queued run with immutable input_snapshot
    Service-->>Router: InvestigationRecord
    Router->>Service: representation(record, detail=True)
    Service->>DB: Read latest run and linked alerts
    Service-->>Router: InvestigationDetail
    Router->>DB: Commit transaction
    Router-->>Client: HTTP 202 + Location header
    Note over DB,Worker: Once committed, the run is available for claiming
    Worker->>DB: claim_run(): lock queued row with SKIP LOCKED
    DB-->>Worker: Run snapshot and worker token after committing running state
    Worker->>Worker: investigate(input_snapshot, store)
    Worker->>DB: RunStore: persist evidence, progress, final report/status
    Client->>Router: GET /investigations
    Router->>DB: list_investigations(): select cases
    Router->>Service: representation(record) for each case
    Service->>DB: Read latest run summary
    Service-->>Router: Investigation summaries
    Router-->>Client: HTTP 200: saved cases and latest-run summaries
```

The successful new-case path is shown above. A repeated key with the same input returns the existing case; a conflicting key returns HTTP 409. [`InvestigationService.create()`](src/relay/investigations/service.py) calls `queue_run()`, which saves the selected alerts, each alert's first firing deployment observation, and the fixed window into the run snapshot. The handler commits before returning HTTP 202. The worker can claim the row as soon as that commit completes, even before the response reaches the client.

For a rerun, the [`rerun()` route](src/relay/investigations/router.py) calls `InvestigationService.rerun()` → `queue_run()` in a transaction. It retains the case membership/window and snapshots the latest linked alert state. An already active run causes HTTP 409. Read handlers such as `list_investigations()`, `list_runs()`, `get_run()`, and `get_evidence()` return saved data; they never invoke the agent. Run/evidence reads check that the requested run belongs to the investigation.

### Worker execution and agent function calls

[`worker.main()`](src/relay/investigator/worker.py) repeatedly calls `process_one()`. Each worker executes one run at a time. [`claim_run()`](src/relay/investigations/jobs.py) locks the oldest queued row with `FOR UPDATE SKIP LOCKED`, sets it running with an ownership token, and commits before external calls begin. If no job is available, the worker waits up to two seconds before checking again.

```mermaid
flowchart TD
    main["worker.main()"] --> process["process_one()"]
    process --> claim["claim_run()"]
    claim --> found{"Queued run claimed?"}
    found -->|"No"| wait["Wait up to 2 seconds"]
    wait --> process
    found -->|"Yes"| store["Create RunStore(run.id, worker_token)"]
    store --> heartbeat["keep_alive(): RunStore.heartbeat()<br/>Every 15 seconds while running"]
    store --> service["investigate(run.input_snapshot, store)"]
    service --> rules["store.capture(): PrometheusClient.get_alert_rule()<br/>For selected alert names"]
    rules --> baseline["collect_baseline()<br/>Request rate, 5xx rate, p95 latency per service"]
    baseline --> traces["collect_trace_evidence()<br/>Search errors; fall back to service traces if empty<br/>Retrieve up to 3 matching traces per service"]
    traces --> context["Build compact context from snapshot and evidence"]
    context --> agentGraph["build_agent(start, end, store).ainvoke()"]
    agentGraph --> node["investigate_node() → invoke(model_with_tools)"]
    node --> route{"route_investigation(): tool calls?"}
    route -->|"Yes"| tools["ToolNode → recorded() wrapper<br/>store.capture() → original.ainvoke(arguments)"]
    tools --> node
    route -->|"No"| report["report_node() → invoke(model)<br/>Write report without tools"]
    report --> result["Validate nonempty report; return analysis"]
    result --> finish["process_one(): RunStore.finish(analysis=...)<br/>Save report; mark completed"]
    service -.->|"Uncaught exception"| failed["process_one(): RunStore.finish(error=...)<br/>Mark failed; retain collected evidence"]
    finish --> process
    failed --> process
```

[`investigate()`](src/relay/investigator/service.py) first collects historical evidence for the selected services and observation window. [`collect_trace_evidence()`](src/relay/investigator/trace_evidence.py) searches HTTP 4xx/5xx or error-status spans, then searches all service traces only if the error search succeeds with no matches. Alert-rule and trace HTTP/value errors are recorded and tolerated; baseline failures propagate to the worker.

[`build_agent()`](src/relay/investigator/agent.py) creates a LangGraph loop with Flux status, applied demo manifest image, recent applied image candidates, demo image source revision, bounded Git comparison, metric discovery, Prometheus query, and Tempo search/inspection tools. The manifest reader fetches only the affected service's `deploy/demo/<service>.yaml` from an exact Git revision in the public GitHub repository and returns its pinned image digest. The recent images tool starts with Flux's last applied revision and resolves distinct, successful revisions from its bounded reconciliation history. Historical telemetry tools query Prometheus metrics and search Tempo traces for a prior successful revision in a window starting seven minutes after its first reconciliation and lasting at most 30 minutes, stopping before the next successful revision. The seven-minute delay keeps five-minute rate queries within the candidate release after a short rollout settling period. The trace search returns up to five error matches and five general service samples; their IDs can be inspected with the existing trace tool. These tools do not call an earlier revision healthy: Flux history can omit older releases, and a successful apply is not a health check. The image lookup reads only the public `ghcr.io/thms0x/relay-demo-{gateway,checkout,inventory}` images by SHA-256 digest and returns their `org.opencontainers.image.revision` label. The Git comparison resolves both image labels and asks GitHub to compare their source commits, returning only the affected service's `demo-application/<service>/` changes and `deploy/demo/<service>.yaml`, with capped commit and patch output. A manifest digest is a GitOps selection, not proof of what ran in a Pod at alert time; the label is a build claim, and a diff alone does not establish cause. `record_tool()` wraps each tool in `recorded()` to persist its execution. `route_investigation()` chooses between another tool round and `report_node()`. The graph has a 25-step recursion limit. Rejected agent queries with HTTP 400/422 are recorded and returned as `query_rejected` feedback so the model can revise them; other uncaught failures propagate.

The agent can inspect one commit from a comparison to see which service code or manifest lines changed in that commit. Both Git tools read the public repository through GitHub's API and cap file lists, patch text, and response size. GitHub may omit patches for binary or large files; the tool reports these as missing rather than treating them as unchanged.

[`RunStore.capture()`](src/relay/investigations/jobs.py) calls `start_step()` → the external operation → `finish_step()` and commits the step before and after the operation. Model calls use `start_step()`/`finish_step()` plus `metadata()` to save usage. The heartbeat task runs alongside the investigation and is stopped when it ends. Each queue check marks runs with heartbeats older than 90 seconds as failed; ownership checks prevent a worker that lost its lease from writing late results. `process_one()` handles graceful interruption and failures while preserving saved evidence.

## Docker

The backend Compose stack builds the API and starts PostgreSQL. Configure model credentials in a local `.env` file; Compose injects that file at **runtime** through `env_file`. Do not pass credentials as Docker build arguments or add them to the Dockerfile. The frontend and observability services use the logical `relay-shared` network, mapped to the existing external `sentinelops-shared` network by default.

```sh
cd platform/backend
# First-time setup only, if the network does not exist:
docker network create "${RELAY_NETWORK_NAME:-sentinelops-shared}"
# Create your local .env with the model credentials required by the investigator.
docker compose up --build -d
```

The API listens on `http://127.0.0.1:8001`; `GET /health` checks the process. Database initialization and observability setup retain their existing workflows.

### Upgrading from SentinelOps

The Python package and CLI are now `relay`: use `uvicorn relay.main:app`, `python -m relay.init_db`, and `python -m relay.investigator.worker`. Update external launch commands that import the old package. API paths and database tables are unchanged by the rebrand; no database migration is required for this rename.

Compose retains the PostgreSQL role `sentinelops_user`, database `sentinelops_db`, and physical volume `backend_sentinelops_data`. The legacy logical volume key `sentinelops_data` is also retained to match existing Compose volume labels. This keeps existing alerts, reports, and evidence accessible. If your previous Compose project used a different project name or volume, set `RELAY_DATA_VOLUME` to that existing volume before starting the stack. Do not point an existing installation at a new empty volume.

All three stacks map `relay-shared` to the physical network selected by `RELAY_NETWORK_NAME` (default `sentinelops-shared`). For a new installation, you may set `RELAY_NETWORK_NAME=relay-shared` consistently in all three stacks and create that network first. `RELAY_DATA_VOLUME` can similarly select a new volume for a fresh installation. Keep existing physical storage names during upgrades.

Rebuild/recreate the demo observability stack first to add `relay-prometheus` and `relay-tempo`, then the backend/worker, then the frontend. The old API and telemetry DNS aliases remain available for clients during the transition. The demo accepts `x-relay-test-failure: true` and the legacy header only when `ENABLE_FAILURE_INJECTION=true`.

The build context is an allowlist: only the Dockerfile, ignore rules, dependency metadata, README, application source, and safe root-level `.env` examples are admitted. Secret-file patterns, host virtual environments, caches, and artifacts are also excluded inside the source tree. The Dockerfile separately copies only dependency metadata, README, and `src/`, so runtime configuration is never an image input. The image creates its own virtual environment from `uv.lock` and installs the project non-editably.

The API runs as the dedicated `relay` user (`10001:10001`). Application code and dependencies remain root-owned and readable; `/home/relay` is writable for runtime libraries that need a home directory. No application write access to `/app` is required.

## Reproducible build inputs

The backend Dockerfile pins Python to an explicit patch version/Debian variant and uv to an explicit release, both with immutable registry manifest digests. Python dependencies use `uv sync --locked`; automatic Python downloads are disabled so the pinned interpreter is used. Build caches are not retained in the image.

To update a pin, pull the intended release, inspect its registry digest and reported version, and update the tag **and** digest together. Verify the build using an isolated context with harmless sentinel files, inspect the image layers for those values, and confirm non-root API startup and a healthy `/health` endpoint. Keep `uv.lock` changes explicit if updating Python dependencies. Digest pins require deliberate updates to receive upstream security fixes; they do not claim the complete image is bit-for-bit reproducible.

## Alerts and investigations

Alerts store Alertmanager occurrences independently of agent execution. PostgreSQL deduplicates `(fingerprint, started_at)` across firing and resolved alerts. Resolutions affect only the matching occurrence; resolution-before-firing deliveries cannot reopen it. `alert_events` preserves every accepted delivery, including duplicates and stale transitions. Firing events include a best-effort Kubernetes observation for the selected demo service. A newly opened firing occurrence queues one investigation; the worker runs it after the webhook transaction commits. Duplicate and resolved deliveries do not queue another run.

An investigation is a case with a title and a fixed, shared observation window. A newly opened firing alert creates one automatically. The manual API can also select one or more existing alerts; `investigation_alerts` links them without copying the canonical records. An alert can participate in several cases. A case's execution state comes from its latest run, independently of alert resolution.

Each `investigation_runs` row retains an immutable input snapshot, run number, queued/running/completed/failed status, model identity, usage totals, report, errors, and execution timestamps. Each `investigation_evidence` row belongs to a run and retains a collection step's source, tool/query arguments, returned data, execution times, and errors. Baseline metrics, loaded alert rules, retrieved traces, and agent tool responses are persisted as they are collected. Existing tool response limits still apply. Message transcripts and provider reasoning are not stored. Reports and evidence survive navigation, browser closure, and API restarts.

Prometheus queries issued by the agent that are rejected with HTTP 400 or 422 are retained as failed evidence steps and returned to the agent as `query_rejected` feedback so it can revise the query or continue with other evidence. Range-query expressions must return an instant vector or scalar; for example, use `up{job="inventory"}` for samples over the assigned window or `min_over_time(up{job="inventory"}[30m])` for a rolling minimum. A rejected query is not evidence that no matching data exists. Other uncaught tool failures still fail the run and retain collected evidence.

The worker uses PostgreSQL as its queue; no additional queue dependency is required. It claims jobs with `FOR UPDATE SKIP LOCKED`, commits before making external calls, and saves progress in short transactions. One active run per case is enforced by a partial unique index. Request UUIDs make case creation and reruns idempotent; reusing a key for different inputs returns HTTP 409. Automatic cases use a deterministic key based on the alert ID. Their observation window starts five minutes before the alert start when it is recent, is capped at 30 minutes before receipt for delayed alerts, and ends at webhook receipt. Cases retain their original alert membership/window; rerunning snapshots the latest alert state into a new run.

### API

| Request                                           | Behavior                                                                               |
| ------------------------------------------------- | -------------------------------------------------------------------------------------- |
| `POST /webhooks/alertmanager`                     | Save alerts/events and queue one investigation per new firing occurrence; return `{created, alerts}` in payload order. |
| `GET /alerts`, `GET /alerts/{id}`                 | Read stored alert occurrences.                                                         |
| `GET /alerts/{id}/events`                         | Read delivery history.                                                                 |
| `POST /investigations`                            | Create a case and queue its first run atomically; HTTP 202 and a Location header.      |
| `GET /investigations`, `GET /investigations/{id}` | Read cases with latest-run summaries; details include linked alerts. Add `?alert_id={id}` to the list to show cases linked to one alert. |
| `GET /investigations/{id}/runs`                   | Read run summaries, newest first.                                                      |
| `POST /investigations/{id}/runs`                  | Queue another run; HTTP 202, or 409 if another run is active.                          |
| `GET /investigations/{id}/runs/{run_id}`          | Read the saved report, input snapshot, model, and usage.                               |
| `GET /investigations/{id}/runs/{run_id}/evidence` | Read ordered evidence, including partially collected evidence from failed runs.        |

Both creation endpoints require an `Idempotency-Key` header containing a UUID. Creating a case accepts `alert_ids`, optional `title` (1–255 characters), `window_start`, and `window_end`. Times must include a timezone and define a positive window of at most 24 hours. Multiple services use the same window; instant queries are anchored at its end. List/run-summary endpoints omit evidence bodies and report text.

The old `/incidents` API and synchronous `/incidents/{id}/investigate` endpoint are retired. Deploy the matching frontend with this backend. Existing browser incident links redirect to alert pages.

Webhook validation retains the occurrence fix: only `firing`/`resolved` statuses, timezone-aware timestamps, and database-compatible field lengths are accepted. Resolved alerts require a real end at or after their start; Alertmanager's zero end means unknown for firing alerts. Invalid batches return 422 before writes. Alert fields use `fingerprint`, `started_at`, `ended_at`, `labels`, and `annotations`.

### Trace collection

Baseline trace collection first searches spans for the selected service with HTTP 4xx/5xx responses or OpenTelemetry error status, supporting both `http.status_code` and `http.response.status_code`. When that search succeeds with no matches, it performs a bounded general trace search for the same service and observation window. Both searches and retrieved traces are saved as evidence. Failed searches remain unavailable evidence rather than triggering an unlabelled fallback.

The agent receives the search scope (`error_traces` or `service_traces`), sampled error-match count, sampled match count, and search limit. Counts are returned samples rather than total traffic. General samples can include successful requests; HTTP 4xx responses do not by themselves establish a server outage. Trace retrieval remains capped at three traces per service and 25 summarized spans per trace. The agent can still perform targeted TraceQL searches through its existing tools.

### Worker operation

Compose starts `worker` from the same image as the API, using the same runtime model/telemetry configuration. Outside Compose, run `python -m relay.investigator.worker` alongside the API. Each worker processes one job at a time; additional workers safely share the queue. Workers heartbeat every 15 seconds. When a worker claims work, it marks runs with heartbeats older than 90 seconds failed with `worker_interrupted`. Graceful shutdown also marks an in-flight run interrupted. Worker tokens fence late results from expired owners. Interrupted runs retain evidence and require an explicit rerun; model calls are not automatically replayed.

```mermaid
flowchart TD
    queued["queued: queue_run() saves an input snapshot"] --> claim["claim_run(): lock the oldest queued row with SKIP LOCKED"]
    claim --> running["running: assign worker_token; process_one() calls investigate()"]
    running --> capture["RunStore.capture(): start_step() → operation() → finish_step()"]
    capture --> running
    running --> heartbeat["RunStore.heartbeat() every 15 seconds"]
    heartbeat --> running
    running --> outcome{"Investigation outcome"}
    outcome -->|"Report"| completed["RunStore.finish(analysis=...): completed"]
    outcome -->|"Error or shutdown"| failed["RunStore.finish(error=...): failed; keep evidence"]
    running -.->|"Heartbeat older than 90 seconds at next claim_run()"| expired["failed: worker_interrupted; keep evidence"]
    failed --> rerun["Explicit rerun() creates a new queued run"]
    expired --> rerun
```

Every `RunStore` write calls `locked_run()` to verify the run is still `running` and the worker token matches. If the check fails, it raises `LeaseLost` and the old worker cannot save a late result.

Inspect worker logs and queued/running/failed run summaries when diagnosing progress. A stopped worker leaves new jobs queued until one is started. The API's `/health` endpoint remains a process check, not a worker/model availability check.

### Existing databases

`relay.init_db` creates the current schema for **new databases only**. Existing databases must apply the versioned migrations exactly once, with a backup and writers stopped. From this directory:

```sh
docker compose stop backend worker
# Back up before applying migrations:
docker compose exec -T postgres pg_dump -U sentinelops_user -d sentinelops_db > relay-before-investigations.sql
# Apply 001 only if the occurrence migration has not already been applied:
docker compose exec -T postgres psql -U sentinelops_user -d sentinelops_db -v ON_ERROR_STOP=1 < migrations/001_alert_occurrences.sql
# Apply 002 after 001 has succeeded:
docker compose exec -T postgres psql -U sentinelops_user -d sentinelops_db -v ON_ERROR_STOP=1 < migrations/002_investigations.sql
# Apply 003 after 002 has succeeded:
docker compose exec -T postgres psql -U sentinelops_user -d sentinelops_db -v ON_ERROR_STOP=1 < migrations/003_alert_deployment_evidence.sql
docker compose up --build -d backend worker
```

Migration 002 transactionally renames `incidents` to `alerts` and `incident_events` to `alert_events`, preserves IDs and all existing history, converts `open` alert status to `firing`, and creates the investigation tables. It does not fabricate cases or reports from legacy alerts. Original receipt bounds and nullable legacy starts/end/resolution timestamps remain intact. Migration 003 adds a nullable deployment observation to each alert event; existing events remain without one. Migration 001 aborts if legacy duplicate occurrence identities require reconciliation. Do not rerun already applied migrations; failures roll back that migration's transaction. Restoring the backup is required to roll back the full deployment; the old backend cannot use the renamed schema.

### Regression tests

Tests use unittest and locked application dependencies. PostgreSQL tests create/drop uniquely named schemas; use a test database account with schema-creation permission. Telemetry/model calls are mocked. The live frontend test is separately opt-in.

```sh
uv sync --locked
export TEST_DATABASE_URL='postgresql+asyncpg://user:password@127.0.0.1:5433/test_database'
DATABASE_URL="$TEST_DATABASE_URL" PYTHONPATH=src uv run --locked python -m unittest discover -s tests -v
```

Without `TEST_DATABASE_URL`, PostgreSQL tests are skipped. CI runs the full backend suite against PostgreSQL 17, including occurrence regressions, migration preservation, reusable case links, idempotent concurrent submissions, worker claims/leases, interrupted runs, reports, and partial evidence.
