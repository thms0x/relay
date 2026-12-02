# Relay frontend

React, TypeScript, Vite, Tailwind CSS, React Router, Lucide, and `react-markdown` with GitHub-flavored Markdown. Fonts are served locally. All application data comes from the existing FastAPI service; synthetic data exists only in `tests/`.

## Architecture

The browser renders pages and reads saved backend state. The backend worker executes investigations independently; see the [backend architecture and flows](../backend/README.md#architecture) for the queue and agent internals.

```mermaid
flowchart TD
    entry["main.tsx: render App"] --> router["App.tsx: BrowserRouter + Layout"]
    router --> alerts["/alerts and /alerts/:id<br/>Dashboard, AlertDetail"]
    router --> cases["/investigations<br/>Investigations"]
    router --> create["/investigations/new<br/>NewInvestigation"]
    router --> detail["/investigations/:id<br/>InvestigationDetailPage → CaseContent"]
    alerts --> linked["GET /investigations?alert_id=...<br/>linked cases and status"]
    alerts --> polling["usePollingResource(load)"]
    linked --> polling
    create --> reads["useResource(load)"]
    detail --> reads
    cases --> polling["usePollingResource(load)"]
    detail --> polling
    create --> writes["submit() → createInvestigation()"]
    detail --> rerun["rerun() → startRun()"]
    reads --> client["api/client.ts: request() → fetch()"]
    polling --> client
    writes --> client
    rerun --> client
    client --> proxy["/api/*<br/>Vite proxy in development<br/>Nginx proxy in Docker"]
    proxy --> api["FastAPI<br/>/alerts, /investigations, nested runs/evidence"]
    alertmanager["Alertmanager firing webhook"] --> api
    api --> queued["Automatic case and queued run"]
    queued --> polling
```

[`App.tsx`](src/App.tsx) maps URLs to pages. [`Investigations.tsx`](src/pages/Investigations.tsx) contains the investigation list, form, and detail components. [`api/client.ts`](src/api/client.ts) centralizes HTTP calls and turns network, HTTP, and unexpected-content errors into `ApiError`. With the default `/api` configuration, the proxy removes that prefix before forwarding to FastAPI.

### Automatic and manual investigations

When Alertmanager delivers a new firing alert, the backend creates a case and queues its first run. The alerts page updates automatically, and each alert detail page lists its linked investigations and current run status. The browser only reads this saved state; leaving the page does not interrupt the worker.

The form remains available for older alerts, multiple alerts in one case, or a custom observation window. It loads alerts with `useResource(listAlerts)`, derives an initial window with `defaultWindow()`, and validates that at least one alert is selected and the UTC window is positive and at most 24 hours.

```mermaid
sequenceDiagram
    actor User
    participant Form as NewInvestigation
    participant Client as api/client.ts
    participant API as FastAPI via /api proxy
    participant Detail as CaseContent

    User->>Form: Select alerts/window and submit
    Form->>Form: submit(event): validate, build payload, retain UUID key
    Form->>Client: createInvestigation(payload, key)
    Client->>API: POST /investigations + Idempotency-Key
    API-->>Client: HTTP 202: saved case and queued run summary
    Client-->>Form: InvestigationDetail
    Form->>Detail: navigate(/investigations/:id)
    Note over API,Detail: Separate backend worker executes the queued run
    Detail->>Client: getInvestigation(id), listRuns(id)
    Client->>API: GET case and run summaries
    API-->>Client: Saved state
    Client-->>Detail: Render linked alerts and run status
    User->>Detail: Run again, when no run is active
    Detail->>Detail: rerun(): retain UUID key
    Detail->>Client: startRun(id, key)
    Client->>API: POST /investigations/:id/runs + Idempotency-Key
    API-->>Client: HTTP 202: new queued run summary
    Client-->>Detail: RunSummary
    Detail->>Detail: setParams({run: result.id}) selects new run
```

`submit()` reuses its key when the same payload is retried while the form remains mounted; a changed payload gets a new key. `rerun()` retains its key after an error and clears it after success. Neither the client nor polling automatically retries POST requests. Submission errors appear in `ErrorState`.

### Reading progress, reports, and evidence

The detail page selects the run from `?run=...`, or the newest run when that parameter is absent. Reports and evidence are fetched separately from run summaries.

```mermaid
flowchart TD
    mount["CaseContent mounts"] --> caseRead["useResource(loadCase)<br/>getInvestigation(id)"]
    mount --> poll["usePollingResource(loadRuns)<br/>listRuns(id)"]
    poll --> summaries["Saved run summaries"]
    summaries --> selectRun["Select URL run ID or newest run"]
    selectRun --> runRead["useResource(loadRun, status)<br/>getRun(id, selected)"]
    selectRun --> evidenceRead["useResource(loadEvidence, status + heartbeat_at)<br/>getEvidence(id, selected)"]
    runRead --> report["Render Report Markdown and model usage"]
    evidenceRead --> metrics["baselinesFromEvidence() → MetricEvidence"]
    evidenceRead --> raw["Expandable saved step arguments/results/errors"]
    caseRead --> linked["Title, fixed window, linked alerts"]
    summaries --> badge["Queued/running/completed/failed status"]
    summaries --> delay["Wait 2 seconds after request settles"]
    delay --> poll
```

Changing the selected run reloads its report and evidence. A status change refreshes both reads; a heartbeat change also refreshes evidence. [`use-polling-resource.ts`](src/hooks/use-polling-resource.ts) refreshes the alert dashboard, alert details, linked investigations, case list, and run status while mounted. It keeps the last successful data if a poll fails and supports a manual refresh. [`use-resource.ts`](src/hooks/use-resource.ts) handles other reads. Both hooks abort outstanding reads on cleanup; the polling hook also clears its timer. Closing the page leaves backend work running, and reopening it reads the persisted results.

## Run with Docker

Start the existing backend stack first using its normal configuration. The frontend joins the logical `relay-shared` network (mapped to the existing external `sentinelops-shared` network by default) and connects to the backend's `relay-api:8000` alias. When upgrading, recreate the demo observability services and backend before starting the new frontend; see the [backend upgrade notes](../backend/README.md#upgrading-from-sentinelops).

```sh
cd platform/frontend
docker compose up --build -d
```

Open <http://localhost:8080>. No host Node.js installation is required. The multi-stage Dockerfile installs locked dependencies and builds with Node.js 24, then copies only the production assets into an Nginx runtime. Nginx serves the SPA and proxies `/api/*` to FastAPI without the `/api` prefix. This supports direct detail-page URLs and queued investigations. The existing 300-second upstream timeout remains compatible with other requests. Backend errors are passed through, and investigation POSTs are not retried automatically.

The shared network must already exist, as required by the backend and demo Compose files. For first-time setup, create it once with `docker network create "${RELAY_NETWORK_NAME:-sentinelops-shared}"`. To use a new physical network called `relay-shared`, set `RELAY_NETWORK_NAME=relay-shared` consistently in all three stacks. The frontend can start while the backend is unavailable; API requests then return a gateway error until it is reachable. Docker DNS is refreshed when the backend container is recreated. The container health check at `/healthz` checks the frontend server independently of backend availability.

Compose settings can be supplied in the shell or in `platform/frontend/.env` (copy `.env.example` if useful):

| Variable        | Default                 | Purpose                                                                                                                                 |
| --------------- | ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `FRONTEND_PORT` | `8080`                  | Host port, bound to `127.0.0.1` like the backend.                                                                                       |
| `BACKEND_URL`   | `http://relay-api:8000` | Runtime upstream origin reachable from the frontend container; use a scheme, host, and optional port, without a path or trailing slash. |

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

Open the local URL printed by Vite. The default `/api` proxy forwards to `http://127.0.0.1:8001`, the host port in the backend's existing Compose file. Run the updated backend so the alert detail page can read `/investigations?alert_id=...`.

| Variable            | Default                 | Purpose                                                                                                                            |
| ------------------- | ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `API_PROXY_TARGET`  | `http://127.0.0.1:8001` | Server-side proxy target for Vite development and preview.                                                                         |
| `VITE_API_BASE_URL` | `/api`                  | Public API prefix embedded into the browser build. An absolute URL requires that server to allow the frontend origin through CORS. |

Never put credentials or model API keys in `VITE_` variables; they are public. Restart Vite after changing environment variables.

## Features and API

- **Alerts**: live date-grouped alert occurrences with search/filtering, firing/resolved counts, an activity chart, original metadata, delivery history, and linked investigations. Legacy `/incidents` browser URLs redirect to `/alerts`.
- **Investigations**: new firing alerts are investigated automatically. Manual cases remain available for one or more selected alerts with an editable shared UTC observation window of at most 24 hours. Alerts can be reused across cases. Selecting an alert starts with its start time plus/minus five minutes; legacy unknown starts use receipt time.
- **Run history**: queued/running/completed/failed agent runs, saved reports, model usage, baseline metrics, trace/rule responses, and individual tool evidence. Older runs remain selectable after reruns. Alert resolution is independent of run completion.
- Background jobs continue after navigation or browser closure. Polling restores progress from PostgreSQL after reload; report and evidence reads are separate. Failed runs retain previously collected evidence.
- Safe Markdown rendering, copy/download actions, expandable queries/samples and evidence records, responsive layouts, keyboard navigation, visible focus, and accessible loading/error states.

`src/api/types.ts` mirrors the alert and investigation backend schemas. Reads use `/alerts`, `/alerts/{id}/events`, `/investigations`, `/investigations?alert_id={id}`, `/investigations/{id}`, and nested `/runs/{run_id}` and `/evidence` resources. Creating a manual case posts `{alert_ids, title?, window_start, window_end}` to `/investigations`; rerunning posts to `/investigations/{id}/runs`. Both return HTTP 202 and require a UUID `Idempotency-Key`. The form retains its key when retrying the same submission. HTTP 409 indicates an active run or a conflicting request key. The old incident API is removed; update the frontend/backend together.

There is no browser-memory report store or requirement to keep a tab open. The server worker must be running to process queued jobs. Cancellation and editing case membership/windows are outside this version. List endpoints return summaries without report/evidence bodies; filtering still uses the returned alert list.

## Validation

```sh
npm run typecheck
npm run lint
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

The deterministic browser suite mocks API contracts and covers desktop/mobile alert filtering, selection, shared-window validation, idempotent submission retries, polling, reload persistence, reruns, partial failures, saved evidence, report download, legacy redirects, and error states. Axe checks the saved report screen. Screenshots and failure traces are written to ignored `test-results/`.

An optional live browser test reads the running backend and invokes **one real investigation** (which may incur model usage):

```sh
LIVE_API_TESTS=1 npm run test:e2e -- tests/live.spec.ts --project=desktop --workers=1
```

Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to use an existing Chromium executable, or `PLAYWRIGHT_BROWSERS_PATH` if browsers are installed outside Playwright's default cache. The `minimatch` override keeps the lint tooling on the patched 11.x release; remove it when upstream tooling adopts that version.

## Build and deploy without Docker

`npm run build` produces `dist/`. `npm run preview` serves that build locally with the same API proxy; Vite preview is for local verification, not production hosting.

The Docker deployment above includes the production server and proxy. For other static hosting, serve the built files behind a same-origin reverse proxy that forwards `/api/*` to FastAPI **without** the `/api` prefix and falls back to `index.html` for client routes such as `/investigations/{id}`. The Vite proxy is not bundled into `dist/`. Investigation POSTs enqueue work immediately; the UI reads progress and saved results independently. Apply access controls at the existing API/deployment boundary.

Example location blocks inside an existing Nginx server (adjust the static root and upstream for your deployment):

```nginx
root /srv/relay/frontend/dist;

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
src/hooks/         Abortable reads and background-progress polling
src/lib/           Filtering, UTC formatting, windows, and evidence adapters
src/pages/         Alerts, case creation, saved investigations, and run detail
src/styles.css     Design tokens, components, Markdown, and responsive styling
tests/             Synthetic contracts, unit tests, browser tests, optional live test
```
