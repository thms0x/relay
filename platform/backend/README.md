# Relay backend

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

Alerts store Alertmanager occurrences independently of agent work. PostgreSQL deduplicates `(fingerprint, started_at)` across firing and resolved alerts. Resolutions affect only the matching occurrence; resolution-before-firing deliveries cannot reopen it. `alert_events` preserves every accepted delivery, including duplicates and stale transitions. Webhooks never start the agent or create investigation cases.

An investigation is a manually created case with a title and a fixed, shared observation window. Select one or more existing alerts; `investigation_alerts` links them without copying the canonical records. An alert can participate in several cases. A case's execution state comes from its latest run, independently of alert resolution.

Each `investigation_runs` row retains an immutable input snapshot, run number, queued/running/completed/failed status, model identity, usage totals, report, errors, and execution timestamps. Each `investigation_evidence` row belongs to a run and retains a collection step's source, tool/query arguments, returned data, execution times, and errors. Baseline metrics, loaded alert rules, retrieved traces, and agent tool responses are persisted as they are collected. Existing tool response limits still apply. Message transcripts and provider reasoning are not stored. Reports and evidence survive navigation, browser closure, and API restarts.

Prometheus queries issued by the agent that are rejected with HTTP 400 or 422 are retained as failed evidence steps and returned to the agent as `query_rejected` feedback so it can revise the query or continue with other evidence. Range-query expressions must return an instant vector or scalar; for example, use `up{job="inventory"}` for samples over the assigned window or `min_over_time(up{job="inventory"}[30m])` for a rolling minimum. A rejected query is not evidence that no matching data exists. Other uncaught tool failures still fail the run and retain collected evidence.

The worker uses PostgreSQL as its queue; no additional queue dependency is required. It claims jobs with `FOR UPDATE SKIP LOCKED`, commits before making external calls, and saves progress in short transactions. One active run per case is enforced by a partial unique index. Request UUIDs make case creation and reruns idempotent; reusing a key for different inputs returns HTTP 409. Cases retain their original alert membership/window; rerunning snapshots the latest alert state into a new run.

### API

| Request | Behavior |
| --- | --- |
| `POST /webhooks/alertmanager` | Save alerts/events; return `{created, alerts}` for firing deliveries in payload order. |
| `GET /alerts`, `GET /alerts/{id}` | Read stored alert occurrences. |
| `GET /alerts/{id}/events` | Read delivery history. |
| `POST /investigations` | Create a case and queue its first run atomically; HTTP 202 and a Location header. |
| `GET /investigations`, `GET /investigations/{id}` | Read cases with latest-run summaries; details include linked alerts. |
| `GET /investigations/{id}/runs` | Read run summaries, newest first. |
| `POST /investigations/{id}/runs` | Queue another run; HTTP 202, or 409 if another run is active. |
| `GET /investigations/{id}/runs/{run_id}` | Read the saved report, input snapshot, model, and usage. |
| `GET /investigations/{id}/runs/{run_id}/evidence` | Read ordered evidence, including partially collected evidence from failed runs. |

Both creation endpoints require an `Idempotency-Key` header containing a UUID. Creating a case accepts `alert_ids`, optional `title` (1–255 characters), `window_start`, and `window_end`. Times must include a timezone and define a positive window of at most 24 hours. Multiple services use the same window; instant queries are anchored at its end. List/run-summary endpoints omit evidence bodies and report text.

The old `/incidents` API and synchronous `/incidents/{id}/investigate` endpoint are retired. Deploy the matching frontend with this backend. Existing browser incident links redirect to alert pages.

Webhook validation retains the occurrence fix: only `firing`/`resolved` statuses, timezone-aware timestamps, and database-compatible field lengths are accepted. Resolved alerts require a real end at or after their start; Alertmanager's zero end means unknown for firing alerts. Invalid batches return 422 before writes. Alert fields use `fingerprint`, `started_at`, `ended_at`, `labels`, and `annotations`.

### Trace collection

Baseline trace collection first searches spans for the selected service with HTTP 4xx/5xx responses or OpenTelemetry error status, supporting both `http.status_code` and `http.response.status_code`. When that search succeeds with no matches, it performs a bounded general trace search for the same service and observation window. Both searches and retrieved traces are saved as evidence. Failed searches remain unavailable evidence rather than triggering an unlabelled fallback.

The agent receives the search scope (`error_traces` or `service_traces`), sampled error-match count, sampled match count, and search limit. Counts are returned samples rather than total traffic. General samples can include successful requests; HTTP 4xx responses do not by themselves establish a server outage. Trace retrieval remains capped at three traces per service and 25 summarized spans per trace. The agent can still perform targeted TraceQL searches through its existing tools.

### Worker operation

Compose starts `worker` from the same image as the API, using the same runtime model/telemetry configuration. Outside Compose, run `python -m relay.investigator.worker` alongside the API. Each worker processes one job at a time; additional workers safely share the queue. Workers heartbeat every 15 seconds. When a worker claims work, it marks runs with heartbeats older than 90 seconds failed with `worker_interrupted`. Graceful shutdown also marks an in-flight run interrupted. Worker tokens fence late results from expired owners. Interrupted runs retain evidence and require an explicit rerun; model calls are not automatically replayed.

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
docker compose up --build -d backend worker
```

Migration 002 transactionally renames `incidents` to `alerts` and `incident_events` to `alert_events`, preserves IDs and all existing history, converts `open` alert status to `firing`, and creates the investigation tables. It does not fabricate cases or reports from legacy alerts. Original receipt bounds and nullable legacy starts/end/resolution timestamps remain intact. Migration 001 aborts if legacy duplicate occurrence identities require reconciliation. Do not rerun already applied migrations; failures roll back that migration's transaction. Restoring the backup is required to roll back the full deployment; the old backend cannot use the renamed schema.

### Regression tests

Tests use unittest and locked application dependencies. PostgreSQL tests create/drop uniquely named schemas; use a test database account with schema-creation permission. Telemetry/model calls are mocked. The live frontend test is separately opt-in.

```sh
uv sync --locked
export TEST_DATABASE_URL='postgresql+asyncpg://user:password@127.0.0.1:5433/test_database'
DATABASE_URL="$TEST_DATABASE_URL" PYTHONPATH=src uv run --locked python -m unittest discover -s tests -v
```

Without `TEST_DATABASE_URL`, PostgreSQL tests are skipped. CI runs the full backend suite against PostgreSQL 17, including occurrence regressions, migration preservation, reusable case links, idempotent concurrent submissions, worker claims/leases, interrupted runs, reports, and partial evidence.
