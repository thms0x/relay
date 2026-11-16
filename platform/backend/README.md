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

To update a pin, pull the intended release, inspect its registry digest and reported version, update the tag **and** digest together, and run the Docker regression tests below. Keep `uv.lock` changes explicit if updating Python dependencies. Digest pins require deliberate updates to receive upstream security fixes; they do not claim the complete image is bit-for-bit reproducible.

## Docker regression tests

The tests use Python's standard library and an accessible Docker daemon. They build in a temporary context containing application inputs and **synthetic** `.env`, credential, cache, and `.venv` markers. They never copy the real local `.env` or host virtual environment. Test images and containers are removed afterward.

```sh
cd platform/backend
SENTINELOPS_DOCKER_TESTS=1 python -m unittest discover -s tests -v
```

The checks verify:

- Docker context filtering excludes local files while retaining safe example configuration.
- Every saved image layer (including compressed layers and files hidden by later layers) and image metadata is free of the synthetic secret value.
- The image uses UID/GID 10001, imports the application, reads runtime-injected configuration, has a writable home and read-only application directory, and starts the normal Uvicorn command with a healthy `/health` endpoint.

No live model credentials, database, model requests, or existing running services are needed. Without `SENTINELOPS_DOCKER_TESTS=1`, these Docker integration tests are explicitly skipped.
