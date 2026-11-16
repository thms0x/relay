import type { Incident } from '../api/types.ts'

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

export function filterIncidents(incidents: Incident[], filters: Filters, now: number): Incident[] {
  const cutoff = filters.period === 'all' ? -Infinity : now - Number(filters.period) * 86_400_000
  const query = filters.search.trim().toLowerCase()
  return incidents
    .filter(
      (incident) =>
        (!filters.status || incident.status === filters.status) &&
        (!filters.severity || incident.severity === filters.severity) &&
        (!filters.service || incident.service === filters.service) &&
        (filters.period === 'all' ||
          (timestamp(incident.created_at) >= cutoff && timestamp(incident.created_at) <= now)) &&
        (!query ||
          [
            incident.title,
            incident.summary,
            incident.service,
            incident.id,
            incident.alert_fingerprint,
          ].some((value) => value.toLowerCase().includes(query))),
    )
    .sort((a, b) => timestamp(b.created_at) - timestamp(a.created_at))
}

export function groupIncidents(incidents: Incident[]): [string, Incident[]][] {
  const groups = new Map<string, Incident[]>()
  for (const incident of incidents) {
    const day = formatDate(incident.created_at, { weekday: 'short' })
    groups.set(day, [...(groups.get(day) || []), incident])
  }
  return [...groups.entries()]
}

export function activityBins(incidents: Incident[], period: Period, now: number, count = 48) {
  const times = incidents.map((item) => timestamp(item.created_at)).filter(Number.isFinite)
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
