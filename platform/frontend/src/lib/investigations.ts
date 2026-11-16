import type { Alert, Baseline, Evidence, MetricSeries } from '../api/types'

export function defaultWindow(alerts: Alert[]) {
  if (!alerts.length) return null
  const times = alerts.map((alert) => Date.parse(alert.started_at || alert.created_at))
  return {
    window_start: new Date(Math.min(...times) - 300_000).toISOString(),
    window_end: new Date(Math.max(...times) + 300_000).toISOString(),
  }
}
export function baselinesFromEvidence(evidence: Evidence[]): Baseline[] {
  const services = new Map<string, Baseline>()
  for (const item of evidence) {
    const { service, query, start, end } = item.arguments
    if (
      item.source !== 'prometheus' ||
      typeof service !== 'string' ||
      typeof query !== 'string' ||
      typeof start !== 'string' ||
      typeof end !== 'string' ||
      !Array.isArray(item.result)
    )
      continue
    const baseline = services.get(service) || {
      service,
      window_start: start,
      window_end: end,
      metrics: {},
    }
    baseline.metrics[item.name] = { query, series: item.result as MetricSeries[] }
    services.set(service, baseline)
  }
  return [...services.values()]
}
