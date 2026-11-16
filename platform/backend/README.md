# SentinelOps backend

## Docker

The backend Compose stack builds the API and starts PostgreSQL. Configure model credentials in a local `.env` file; Compose injects that file at **runtime** through `env_file`. Do not pass credentials as Docker build arguments or add them to the Dockerfile. The frontend and observability services use the external `sentinelops-shared` network, which must already exist.

```sh
cd platform/backend
# First-time setup only, if the network does not exist:
docker network create sentinelops-shared
# Create your local .env with the model credentials required by the investigator.
docker compose up --build -d
```

The API listens on `http://127.0.0.1:8001`; `GET /health` checks the process. Database initialization and observability setup retain their existing workflows.

The build context is an allowlist: only the Dockerfile, ignore rules, dependency metadata, README, application source, and safe root-level `.env` examples are admitted. Secret-file patterns, host virtual environments, caches, and artifacts are also excluded inside the source tree. The Dockerfile separately copies only dependency metadata, README, and `src/`, so runtime configuration is never an image input. The image creates its own virtual environment from `uv.lock` and installs the project non-editably.

The API runs as the dedicated `sentinelops` user (`10001:10001`). Application code and dependencies remain root-owned and readable; `/home/sentinelops` is writable for runtime libraries that need a home directory. No application write access to `/app` is required.

## Reproducible build inputs

The backend Dockerfile pins Python to an explicit patch version/Debian variant and uv to an explicit release, both with immutable registry manifest digests. Python dependencies use `uv sync --locked`; automatic Python downloads are disabled so the pinned interpreter is used. Build caches are not retained in the image.

To update a pin, pull the intended release, inspect its registry digest and reported version, and update the tag **and** digest together. Verify the build using an isolated context with harmless sentinel files, inspect the image layers for those values, and confirm non-root API startup and a healthy `/health` endpoint. Keep `uv.lock` changes explicit if updating Python dependencies. Digest pins require deliberate updates to receive upstream security fixes; they do not claim the complete image is bit-for-bit reproducible.

## Alert occurrences and lifecycle history

An occurrence is identified by `(fingerprint, startsAt)`, including after resolution. PostgreSQL enforces uniqueness on that pair. Different start times create independent incidents, even if both remain open while a resolution is delayed. A resolution changes only its matching occurrence. A resolution delivered before its firing creates a resolved incident that later firing deliveries cannot reopen. These records are visible in incident reads, but resolution-only deliveries do not increase the webhook response's `created` count. The existing response shape (`created`, plus incidents for firing alerts in payload order) is preserved.

Both webhook and alert statuses must be `firing` or `resolved`. `startsAt` and supplied `endsAt` must include a timezone; resolved alerts require an end at or after the start. The Alertmanager zero end (`0001-01-01T00:00:00Z`) is treated as an unknown end for firing alerts. Fingerprints are required and limited to 128 characters; `alertname`, `service`, and `severity` labels are limited to 255, 100, and 50 characters. Invalid batches return HTTP 422 before any alerts are written.

Incident reads include `alert_ended_at` (the alert's `endsAt`), `resolved_at` (receipt time of the first accepted resolution), and `first_received_at`/`last_received_at` (webhook receipt times). `GET /incidents/{id}/events` returns delivery history with each receipt time, alert status, end time, labels, annotations, and outcome: `opened`, `resolved`, `duplicate`, or `stale`. Late firings and conflicting resolutions are recorded as stale; the first resolution's end and receipt time remain unchanged. Duplicate deliveries retain one incident while adding audit events. Row locks and a consistent batch lock order serialize lifecycle writes; incident changes and their events commit atomically.

### Existing databases

`sentinelops.init_db` creates the current schema for **new databases only**. For an existing database, back it up and stop webhook writers, then apply migration 001 once from this directory before starting the updated backend:

```sh
docker compose stop backend
docker compose exec -T postgres psql -U sentinelops_user -d sentinelops_db \
  -v ON_ERROR_STOP=1 < migrations/001_alert_occurrences.sql
# After the migration succeeds:
docker compose up --build -d backend
```

The migration is transactional and replaces the active-fingerprint index with occurrence uniqueness. If legacy rows already share a non-null fingerprint/start pair, it aborts without changing data; reconcile those rows' history before retrying. It preserves incidents with unknown (`NULL`) starts without guessing an occurrence identity, so incoming resolutions cannot close them. Legacy receipt bounds use `created_at` as the only available timestamp; unknown historical end/resolution times remain null, and historical delivery events cannot be reconstructed.

### Regression tests

Tests use the standard library's unittest runner and the locked application dependencies. PostgreSQL tests create and drop uniquely named schemas; use a test database account with schema-creation permission. They cover duplicate and concurrent deliveries, delayed resolution after refiring, resolution before firing, overlapping occurrences, batch lock ordering, transaction rollback, validation, the API, and migration preservation/failure behavior.

```sh
uv sync --locked
export TEST_DATABASE_URL='postgresql+asyncpg://user:password@127.0.0.1:5433/test_database'
DATABASE_URL="$TEST_DATABASE_URL" PYTHONPATH=src uv run --locked python -m unittest discover -s tests -v
```

Without `TEST_DATABASE_URL`, only schema validation tests run; PostgreSQL tests are reported as skipped. GitHub Actions runs the full suite against PostgreSQL 17.
