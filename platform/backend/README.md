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
