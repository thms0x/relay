# SentinelOps Lite frontend

React, TypeScript, Vite, Tailwind CSS, React Router, Lucide, and `react-markdown` with GitHub-flavored Markdown. Fonts are served locally. All application data comes from the existing FastAPI service; synthetic data exists only in `tests/`.

## Run with Docker

Start the existing backend stack first using its normal configuration. The frontend joins the existing external `sentinelops-shared` network and connects to the backend's `sentinelops-api:8000` alias.

```sh
cd platform/frontend
docker compose up --build -d
```

Open <http://localhost:8080>. No host Node.js installation is required. The multi-stage Dockerfile installs locked dependencies and builds with Node.js 24, then copies only the production assets into an Nginx runtime. Nginx serves the SPA and proxies `/api/*` to FastAPI without the `/api` prefix. This supports direct detail-page URLs and synchronous investigations with a 300-second upstream read timeout. Backend errors are passed through, and investigation POSTs are not retried automatically.

The shared network must already exist, as required by the backend and demo Compose files. For first-time setup, create it once with `docker network create sentinelops-shared`. The frontend can start while the backend is unavailable; API requests then return a gateway error until it is reachable. Docker DNS is refreshed when the backend container is recreated. The container health check at `/healthz` checks the frontend server independently of backend availability.

Compose settings can be supplied in the shell or in `platform/frontend/.env` (copy `.env.example` if useful):

| Variable        | Default                       | Purpose                                                                                                                                 |
| --------------- | ----------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `FRONTEND_PORT` | `8080`                        | Host port, bound to `127.0.0.1` like the backend.                                                                                       |
| `BACKEND_URL`   | `http://sentinelops-api:8000` | Runtime upstream origin reachable from the frontend container; use a scheme, host, and optional port, without a path or trailing slash. |

For example, `FRONTEND_PORT=8081 docker compose up --build -d` changes the published port. `BACKEND_URL` is server-side runtime configuration; changing it recreates the container without rebuilding browser assets. The container always builds with the same-origin `/api` prefix. Local environment files, dependencies, and build/test output are excluded from the Docker context.

```sh
docker compose ps
docker compose logs frontend
docker compose down
```

## Run locally without Docker

Use Node.js 22.13+ within the 22.x line, or Node.js 24+, and npm. Start the existing backend using its normal configuration, then:

```sh
cd platform/frontend
npm ci
cp .env.example .env.local
npm run dev
```

Open the local URL printed by Vite. The default `/api` proxy forwards to `http://127.0.0.1:8001`, the host port in the backend's existing Compose file. No backend or CORS changes are needed.

| Variable            | Default                 | Purpose                                                                                                                            |
| ------------------- | ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `API_PROXY_TARGET`  | `http://127.0.0.1:8001` | Server-side proxy target for Vite development and preview.                                                                         |
| `VITE_API_BASE_URL` | `/api`                  | Public API prefix embedded into the browser build. An absolute URL requires that server to allow the frontend origin through CORS. |

Never put credentials or model API keys in `VITE_` variables; they are public. Restart Vite after changing environment variables.

## Features

- Date-grouped incident list with search and status, severity, service, and rolling time filters. Filters survive detail navigation through the URL. Rows render in batches of 50; filtering and aggregates use the entire returned list.
- Total, open, resolved, and affected-service counts; 48 equal-width histogram intervals based on incident creation time. Counts, chart, and list share the same filters. All-time is the initial view so historical incidents remain visible.
- Incident detail with original labels, annotations, alert fingerprint, service, severity, and status. Alert start and incident creation are distinct and displayed in UTC. Legacy naive timestamps are interpreted as UTC, matching the investigator.
- A synchronous investigation action, duplicate-submit prevention, pending indicators, error recovery, and reports retained across client-side navigation. Existing reports remain visible when a rerun fails.
- Safe Markdown rendering with headings, tables, code blocks, lists, and quotes; copy/download actions; expandable baseline Prometheus queries and samples. Raw HTML and external images are disabled.
- Responsive layouts, keyboard tab navigation, visible focus, skip link, reduced-motion support, accessible states, and a text/table alternative to the activity chart.

## API contracts and limits

`src/api/types.ts` mirrors `platform/backend/src/sentinelops/incidents/schemas.py`, `investigator/service.py`, and `investigator/evidence.py`.

| Request                            | Response used by the frontend                                                        |
| ---------------------------------- | ------------------------------------------------------------------------------------ |
| `GET /incidents`                   | `Incident[]`; no server pagination or filter parameters.                             |
| `GET /incidents/{id}`              | `Incident`, including optional alert start, labels, and annotations.                 |
| `POST /incidents/{id}/investigate` | `{ incident_id, service, analysis, baseline }`; returns only when analysis finishes. |

The frontend preserves arbitrary status and severity strings. The backend currently creates `open` incidents and changes them to `resolved` on resolution. An investigation does not change incident status. There are no invented triage states, average investigation times, job endpoints, or investigation histories.

Reports are held in memory for the current tab session and can be downloaded as Markdown. The backend does not persist them, expose progress, or offer cancellation. Navigation within the app keeps the request alive; a browser reload/close loses the response and prompts while a request is pending. A network/proxy failure may leave the server running, so POSTs are never automatically retried. An explicit retry starts another analysis.

The investigator uses alert rules and traces internally but the current response does **not** expose them as structured fields. The frontend displays those details only if they occur in the returned analysis or original metadata; it does not reconstruct rule expressions, invent trace IDs, or synthesize findings. The report's own headings determine its sections. Baseline samples retain the raw Prometheus values, including special values, without assuming units or converting values to percentages.

## Validation

```sh
npm run typecheck
npm run lint
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

The deterministic browser suite intercepts the actual API paths with contract-shaped fixtures. It exercises desktop/mobile filtering, detail navigation, pending requests across routes, duplicate submissions, report download, Markdown safety, raw evidence, null metadata, errors/retries, and keyboard navigation. Axe checks both principal screens for WCAG A/AA issues. Screenshots and failure traces are written to ignored `test-results/`.

An optional live browser test reads the running backend and invokes **one real investigation** (which may incur model usage):

```sh
LIVE_API_TESTS=1 npm run test:e2e -- tests/live.spec.ts --project=desktop --workers=1
```

Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to use an existing Chromium executable, or `PLAYWRIGHT_BROWSERS_PATH` if browsers are installed outside Playwright's default cache. The `minimatch` override keeps the lint tooling on the patched 11.x release; remove it when upstream tooling adopts that version.

## Build and deploy without Docker

`npm run build` produces `dist/`. `npm run preview` serves that build locally with the same API proxy; Vite preview is for local verification, not production hosting.

The Docker deployment above includes the production server and proxy. For other static hosting, serve the built files behind a same-origin reverse proxy that forwards `/api/*` to FastAPI **without** the `/api` prefix and falls back to `index.html` for client routes such as `/incidents/{id}`. The Vite proxy is not bundled into `dist/`. Allow long responses on the investigation route; a five-minute upstream read timeout is a reasonable initial deployment setting and should match actual analysis durations. Apply access controls at the existing API/deployment boundary.

Example location blocks inside an existing Nginx server (adjust the static root and upstream for your deployment):

```nginx
root /srv/sentinelops/frontend/dist;

location /api/ {
    proxy_pass http://127.0.0.1:8001/;
    proxy_http_version 1.1;
    proxy_read_timeout 300s;
}

location / {
    try_files $uri $uri/ /index.html;
}
```

## Structure

```text
src/api/           Backend types and HTTP client
src/components/    Shared layout, UI states, chart, report, and metric evidence
src/hooks/         Abortable read requests
src/lib/           Filtering, UTC formatting, grouping, and histogram calculations
src/pages/         Investigations overview and incident detail
src/state/         In-memory investigation requests and results
src/styles.css     Design tokens, components, Markdown, and responsive styling
tests/             Synthetic contracts, unit tests, browser tests, optional live test
```
