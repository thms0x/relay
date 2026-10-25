FROM python:3.12-slim

# Copy uv into image
COPY --from=ghcr.io/astral-sh/uv:0.12.19 /uv /uvx /bin/

WORKDIR /app

ENV UV_PYTHON_DOWNLOADS=0

ENV PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./

RUN uv sync --locked --no-install-project

COPY src/ ./src/

ENV PYTHONPATH="/app/src"

EXPOSE 8000

CMD ["opentelemetry-instrument", "uvicorn", "inventory.main:app", "--host", "0.0.0.0", "--port", "8000"]