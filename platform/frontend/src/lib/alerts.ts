import type { Alert } from '../api/types.ts'

export const periods = {
  all: 'All time',
  '1': 'Last 24 hours',
  '3': 'Last 3 days',
  '7': 'Last 7 days',
  '30': 'Last 30 days',
}
export type Period = keyof typeof periods
export interface Filters {
  status: string
  severity: string
  service: string
  search: string
  period: Period
}

// Older backend records can contain naive UTC timestamps (see investigator/service.py).
export function timestamp(value: string): number {
  return Date.parse(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`)
}
export function formatDate(
  value: string | number,
  options: Intl.DateTimeFormatOptions = {},
): string {
  const time = typeof value === 'number' ? value : timestamp(value)
  if (!Number.isFinite(time)) return 'Unavailable'
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: 'UTC',
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    ...options,
  }).format(time)
}
export const fullDate = (value: string | number) =>
  `${formatDate(value, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })} UTC`
export const timeOnly = (value: string) =>
  formatDate(value, {
    day: undefined,
    month: undefined,
    year: undefined,
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
export const displayValue = (value: string) =>
  value ? value.charAt(0).toUpperCase() + value.slice(1).replaceAll('_', ' ') : 'Unknown'

export function filterAlerts(alerts: Alert[], filters: Filters, now: number): Alert[] {
  const cutoff = filters.period === 'all' ? -Infinity : now - Number(filters.period) * 86_400_000
  const query = filters.search.trim().toLowerCase()
  return alerts
    .filter(
      (alert) =>
        (!filters.status || alert.status === filters.status) &&
        (!filters.severity || alert.severity === filters.severity) &&
        (!filters.service || alert.service === filters.service) &&
        (filters.period === 'all' ||
          (timestamp(alert.created_at) >= cutoff && timestamp(alert.created_at) <= now)) &&
        (!query ||
          [alert.title, alert.summary, alert.service, alert.id, alert.fingerprint].some((value) =>
            value.toLowerCase().includes(query),
          )),
    )
    .sort((a, b) => timestamp(b.created_at) - timestamp(a.created_at))
}

export function groupAlerts(alerts: Alert[]): [string, Alert[]][] {
  const groups = new Map<string, Alert[]>()
  for (const alert of alerts) {
    const day = formatDate(alert.created_at, { weekday: 'short' })
    groups.set(day, [...(groups.get(day) || []), alert])
  }
  return [...groups.entries()]
}

export function activityBins(alerts: Alert[], period: Period, now: number, count = 48) {
  const times = alerts.map((item) => timestamp(item.created_at)).filter(Number.isFinite)
  const end = period === 'all' ? times.reduce((max, time) => Math.max(max, time), now) : now
  const start =
    period === 'all'
      ? times.reduce((min, time) => Math.min(min, time), end - 86_400_000)
      : end - Number(period) * 86_400_000
  const width = (end - start) / count
  const bins = Array.from({ length: count }, (_, i) => ({
    start: start + i * width,
    end: start + (i + 1) * width,
    count: 0,
  }))
  for (const time of times) {
    if (time < start || time > end) continue
    bins[Math.min(count - 1, Math.floor((time - start) / width))].count++
  }
  return bins
}
