// Mirrors incidents/schemas.py: Incident. Strings are intentionally not enums:
// the backend accepts arbitrary severity and status values.
export interface Incident {
  id: string
  alert_fingerprint: string
  title: string
  service: string
  severity: string
  summary: string
  status: string
  created_at: string
  alert_started_at?: string | null
  alert_labels?: Record<string, string> | null
  alert_annotations?: Record<string, string> | null
}

// investigator/service.py and investigator/evidence.py return these objects.
export interface MetricSeries {
  metric: Record<string, string>
  values: [number, string][]
}
export interface BaselineMetric {
  query: string
  series: MetricSeries[]
}
export interface Investigation {
  incident_id: string
  service: string
  analysis: string
  baseline: {
    service: string
    window_start: string
    window_end: string
    metrics: Record<string, BaselineMetric>
  }
}
