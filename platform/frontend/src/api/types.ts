export interface Alert {
  id: string
  fingerprint: string
  title: string
  service: string
  severity: string
  summary: string
  status: 'firing' | 'resolved'
  created_at: string
  started_at: string | null
  ended_at: string | null
  resolved_at: string | null
  first_received_at: string
  last_received_at: string
  labels: Record<string, string> | null
  annotations: Record<string, string> | null
}
export interface AlertEvent {
  id: string
  alert_id: string
  status: string
  outcome: string
  ended_at: string | null
  received_at: string
  labels: Record<string, string>
  annotations: Record<string, string>
}
export interface MetricSeries {
  metric: Record<string, string>
  values: [number, string][]
}
export interface BaselineMetric {
  query: string
  series: MetricSeries[]
}
export interface Baseline {
  service: string
  window_start: string
  window_end: string
  metrics: Record<string, BaselineMetric>
}
export type RunStatus = 'queued' | 'running' | 'completed' | 'failed'
export interface RunSummary {
  id: string
  investigation_id: string
  number: number
  status: RunStatus
  created_at: string
  started_at: string | null
  finished_at: string | null
  heartbeat_at: string | null
  model: string | null
  error: { type: string; message: string } | null
}
export interface RunDetail extends RunSummary {
  input_snapshot: { alerts: Alert[]; window_start: string; window_end: string }
  analysis: string | null
  usage: Record<string, number> | null
}
export interface Investigation {
  id: string
  title: string
  window_start: string
  window_end: string
  created_at: string
  updated_at: string
  latest_run: RunSummary | null
}
export interface InvestigationDetail extends Investigation {
  alerts: Alert[]
}
export interface CreateInvestigation {
  alert_ids: string[]
  title?: string
  window_start: string
  window_end: string
}
export interface Evidence {
  id: string
  run_id: string
  sequence: number
  source: string
  name: string
  arguments: Record<string, unknown>
  result: unknown
  error: { type: string; message: string } | null
  started_at: string
  finished_at: string | null
}
