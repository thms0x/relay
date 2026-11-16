import type {
  Alert,
  Investigation,
  InvestigationDetail,
  RunDetail,
  Evidence,
} from '../src/api/types.ts'

// Synthetic contract fixtures for automated tests only; never imported by the app.
export const now = Date.parse('2026-11-15T18:30:00Z')
export const alert: Alert = {
  id: '68288e94-73cf-4433-b85d-b953cfd56736',
  fingerprint: '7b4a9f28c1e6d03a',
  title: 'HighErrorRate',
  service: 'orders-api',
  severity: 'critical',
  summary: 'The 5xx error rate exceeded the configured alert threshold.',
  status: 'firing',
  ended_at: null,
  resolved_at: null,
  first_received_at: '2026-11-15T18:10:31Z',
  last_received_at: '2026-11-15T18:10:31Z',
  created_at: '2026-11-15T18:10:31Z',
  started_at: '2026-11-15T18:10:25Z',
  labels: {
    alertname: 'HighErrorRate',
    service: 'orders-api',
    severity: 'critical',
    environment: 'production',
  },
  annotations: {
    summary: 'The 5xx error rate exceeded the configured alert threshold.',
    description: 'Inspect historical request metrics and available traces.',
  },
}
export const alerts: Alert[] = [
  alert,
  {
    ...alert,
    id: '22222222-2222-4222-8222-222222222222',
    title: 'ServiceUnavailable',
    service: 'catalog-api',
    severity: 'high',
    status: 'firing',
    summary: 'The service stopped responding to health checks.',
    created_at: '2026-11-15T16:46:00Z',
  },
  {
    ...alert,
    id: '33333333-3333-4333-8333-333333333333',
    title: 'HighRequestLatency',
    service: 'edge-proxy',
    severity: 'warning',
    status: 'resolved',
    summary: 'The p95 request duration exceeded the alert threshold.',
    created_at: '2026-11-15T14:24:00Z',
  },
  {
    ...alert,
    id: '44444444-4444-4444-8444-444444444444',
    title: 'ElevatedErrorRate',
    service: 'billing-api',
    severity: 'high',
    status: 'resolved',
    summary: 'An elevated rate of failed requests was observed.',
    created_at: '2026-11-14T23:51:00Z',
  },
  {
    ...alert,
    id: '55555555-5555-4555-8555-555555555555',
    title: 'LowRequestVolume',
    service: 'orders-api',
    severity: 'warning',
    status: 'resolved',
    summary: 'Request volume fell below the configured threshold.',
    created_at: '2026-11-14T09:12:00Z',
  },
  {
    ...alert,
    id: '66666666-6666-4666-8666-666666666666',
    title: 'HighMemoryUsage',
    service: 'catalog-api',
    severity: 'warning',
    status: 'resolved',
    summary: 'Memory utilization exceeded the alert threshold.',
    created_at: '2026-11-13T07:03:00Z',
  },
]
export const run: RunDetail = {
  id: '77777777-7777-4777-8777-777777777777',
  investigation_id: '88888888-8888-4888-8888-888888888888',
  number: 1,
  status: 'completed',
  created_at: '2026-11-15T18:15:00Z',
  started_at: '2026-11-15T18:15:01Z',
  finished_at: '2026-11-15T18:15:30Z',
  heartbeat_at: '2026-11-15T18:15:16Z',
  model: 'groq:test-model',
  error: null,
  analysis: '## Findings\n\nErrors increased. The root cause is **unknown**.',
  usage: { input_tokens: 20, output_tokens: 10, total_tokens: 30, calls: 2 },
  input_snapshot: {
    alerts: [alert],
    window_start: '2026-11-15T18:05:25Z',
    window_end: '2026-11-15T18:15:25Z',
  },
}
export const investigation: Investigation = {
  id: run.investigation_id,
  title: 'Checkout investigation',
  window_start: run.input_snapshot.window_start,
  window_end: run.input_snapshot.window_end,
  created_at: run.created_at,
  updated_at: run.finished_at!,
  latest_run: run,
}
export const investigationDetail: InvestigationDetail = { ...investigation, alerts: [alert] }
export const evidence: Evidence[] = [
  {
    id: '99999999-9999-4999-8999-999999999999',
    run_id: run.id,
    sequence: 1,
    source: 'prometheus',
    name: 'request_rate',
    arguments: {
      service: alert.service,
      query: 'sum(rate(http_requests_total{job="orders-api"}[2m]))',
      start: investigation.window_start,
      end: investigation.window_end,
    },
    result: [
      {
        metric: {},
        values: [
          [1794766201, '2.1'],
          [1794766231, '2.8'],
        ],
      },
    ],
    error: null,
    started_at: run.started_at!,
    finished_at: run.finished_at,
  },
]
