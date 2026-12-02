import type {
  Alert,
  AlertEvent,
  CreateInvestigation,
  Evidence,
  Investigation,
  InvestigationDetail,
  RunDetail,
  RunSummary,
} from './types'

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

const baseUrl = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '')

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${baseUrl}${path}`, {
      ...options,
      headers: {
        Accept: 'application/json',
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...options.headers,
      },
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError('We couldn’t reach Relay. Check your connection and try again.', 0)
  }
  if (!response.ok) {
    const message =
      response.status === 404
        ? 'This alert or investigation could not be found.'
        : response.status === 401 || response.status === 403
          ? 'You don’t have access to this request.'
          : response.status === 422
            ? 'The selected alerts or observation window were not accepted.'
            : response.status === 409
              ? 'A run is already active, or this request key was used for different inputs.'
              : response.status === 504
                ? 'The request timed out. The investigation may still be running on the server.'
                : `Relay couldn’t complete the request (HTTP ${response.status}). Please try again.`
    throw new ApiError(message, response.status)
  }
  // Also detects a missing production proxy that serves index.html for API URLs.
  if (!response.headers.get('content-type')?.includes('application/json')) {
    throw new ApiError(
      'The server returned an unexpected response. Check the API connection.',
      response.status,
    )
  }
  return response.json() as Promise<T>
}

export const listAlerts = (signal?: AbortSignal) => request<Alert[]>('/alerts', { signal })
export const getAlert = (id: string, signal?: AbortSignal) =>
  request<Alert>(`/alerts/${encodeURIComponent(id)}`, { signal })
export const getAlertEvents = (id: string, signal?: AbortSignal) =>
  request<AlertEvent[]>(`/alerts/${encodeURIComponent(id)}/events`, { signal })
export const listInvestigations = (signal?: AbortSignal) =>
  request<Investigation[]>('/investigations', { signal })
export const listAlertInvestigations = (alertId: string, signal?: AbortSignal) =>
  request<Investigation[]>(`/investigations?alert_id=${encodeURIComponent(alertId)}`, { signal })
export const getInvestigation = (id: string, signal?: AbortSignal) =>
  request<InvestigationDetail>(`/investigations/${encodeURIComponent(id)}`, { signal })
export const createInvestigation = (payload: CreateInvestigation, key: string) =>
  request<InvestigationDetail>('/investigations', {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
    body: JSON.stringify(payload),
  })
export const listRuns = (id: string, signal?: AbortSignal) =>
  request<RunSummary[]>(`/investigations/${encodeURIComponent(id)}/runs`, { signal })
export const startRun = (id: string, key: string) =>
  request<RunSummary>(`/investigations/${encodeURIComponent(id)}/runs`, {
    method: 'POST',
    headers: { 'Idempotency-Key': key },
  })
export const getRun = (id: string, run: string, signal?: AbortSignal) =>
  request<RunDetail>(`/investigations/${encodeURIComponent(id)}/runs/${encodeURIComponent(run)}`, {
    signal,
  })
export const getEvidence = (id: string, run: string, signal?: AbortSignal) =>
  request<Evidence[]>(
    `/investigations/${encodeURIComponent(id)}/runs/${encodeURIComponent(run)}/evidence`,
    { signal },
  )
export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : 'Something went wrong. Please try again.'
