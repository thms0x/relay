import type { Incident, Investigation } from '../src/api/types.ts'

// Synthetic contract fixtures for automated tests only; never imported by the app.
export const now = Date.parse('2026-11-15T18:30:00Z')
export const incident: Incident = {
  id: '68288e94-73cf-4433-b85d-b953cfd56736',
  alert_fingerprint: '7b4a9f28c1e6d03a',
  title: 'HighErrorRate',
  service: 'orders-api',
  severity: 'critical',
  summary: 'The 5xx error rate exceeded the configured alert threshold.',
  status: 'open',
  created_at: '2026-11-15T18:10:31Z',
  alert_started_at: '2026-11-15T18:10:25Z',
  alert_labels: {
    alertname: 'HighErrorRate',
    service: 'orders-api',
    severity: 'critical',
    environment: 'production',
  },
  alert_annotations: {
    summary: 'The 5xx error rate exceeded the configured alert threshold.',
    description: 'Inspect historical request metrics and available traces.',
  },
}
export const incidents: Incident[] = [
  incident,
  {
    ...incident,
    id: '22222222-2222-4222-8222-222222222222',
    title: 'ServiceUnavailable',
    service: 'catalog-api',
    severity: 'high',
    status: 'open',
    summary: 'The service stopped responding to health checks.',
    created_at: '2026-11-15T16:46:00Z',
  },
  {
    ...incident,
    id: '33333333-3333-4333-8333-333333333333',
    title: 'HighRequestLatency',
    service: 'edge-proxy',
    severity: 'warning',
    status: 'resolved',
    summary: 'The p95 request duration exceeded the alert threshold.',
    created_at: '2026-11-15T14:24:00Z',
  },
  {
    ...incident,
    id: '44444444-4444-4444-8444-444444444444',
    title: 'ElevatedErrorRate',
    service: 'billing-api',
    severity: 'high',
    status: 'resolved',
    summary: 'An elevated rate of failed requests was observed.',
    created_at: '2026-11-14T23:51:00Z',
  },
  {
    ...incident,
    id: '55555555-5555-4555-8555-555555555555',
    title: 'LowRequestVolume',
    service: 'orders-api',
    severity: 'warning',
    status: 'resolved',
    summary: 'Request volume fell below the configured threshold.',
    created_at: '2026-11-14T09:12:00Z',
  },
  {
    ...incident,
    id: '66666666-6666-4666-8666-666666666666',
    title: 'HighMemoryUsage',
    service: 'catalog-api',
    severity: 'warning',
    status: 'resolved',
    summary: 'Memory utilization exceeded the alert threshold.',
    created_at: '2026-11-13T07:03:00Z',
  },
]
export const investigation: Investigation = {
  incident_id: incident.id,
  service: incident.service,
  analysis: `## Incident summary

The **HighErrorRate** alert fired for \`orders-api\`. The available baseline shows an increase in failed requests during the observation window.

## Key observations

| Time (UTC) | Metric | Value |
| --- | --- | --- |
| 18:10:01 | Request rate | 2.1 requests/s |
| 18:10:31 | 5xx error rate | 0.7 errors/s |

## Metric evidence

The following expression was included in the baseline:

\`\`\`promql
sum(rate(http_requests_total{job="orders-api"}[2m]))
\`\`\`

## Root-cause findings

The root cause is **unknown**. The supplied metrics establish an error increase but do not explain the underlying failure.

## Remaining uncertainties

- Endpoint-specific behavior requires further evidence.
- No recovery time can be established from these samples.

> These are synthetic observations used only for frontend tests.`,
  baseline: {
    service: incident.service,
    window_start: '2026-11-15T18:05:31Z',
    window_end: '2026-11-15T18:10:31Z',
    metrics: {
      request_rate: {
        query: 'sum(rate(http_requests_total{job="orders-api"}[2m]))',
        series: [
          {
            metric: {},
            values: [
              [1794766201, '2.1'],
              [1794766231, '2.8'],
            ],
          },
        ],
      },
      error_5xx_rate: {
        query: 'sum(rate(http_requests_total{job="orders-api",status="5xx"}[2m]))',
        series: [{ metric: {}, values: [[1794766231, '0.7']] }],
      },
      p95_latency_seconds: {
        query:
          'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{job="orders-api"}[5m])))',
        series: [],
      },
    },
  },
}
