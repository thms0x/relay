FROM ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 AS uv

FROM python:3.12.16-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --system --gid 10001 sentinelops \
    && useradd --system --uid 10001 --gid sentinelops \
       --create-home --home-dir /home/sentinelops sentinelops

WORKDIR /app

COPY pyproject.toml uv.lock ./

RUN uv sync --locked --no-dev --no-install-project

# Copy only application inputs, independently of the build-context exclusions.
COPY README.md ./
COPY src/ ./src/

RUN uv sync --locked --no-dev --no-editable

# Code and dependencies remain root-owned/readable; only the user's home is writable.
USER 10001:10001

EXPOSE 8000

CMD ["uvicorn", "sentinelops.main:app", "--host", "0.0.0.0", "--port", "8000"]
