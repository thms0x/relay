import type { Incident, Investigation } from './types'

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
      headers: { Accept: 'application/json' },
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError('We couldn’t reach SentinelOps. Check your connection and try again.', 0)
  }
  if (!response.ok) {
    const message =
      response.status === 404
        ? 'This incident could not be found.'
        : response.status === 401 || response.status === 403
          ? 'You don’t have access to this request.'
          : response.status === 422
            ? 'The incident ID or request was not accepted.'
            : response.status === 504
              ? 'The request timed out. The investigation may still be running on the server.'
              : `SentinelOps couldn’t complete the request (HTTP ${response.status}). Please try again.`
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

export const listIncidents = (signal?: AbortSignal) => request<Incident[]>('/incidents', { signal })
export const getIncident = (id: string, signal?: AbortSignal) =>
  request<Incident>(`/incidents/${encodeURIComponent(id)}`, { signal })
// No retry or artificial timeout: repeating this POST starts another investigation.
export const investigateIncident = (id: string) =>
  request<Investigation>(`/incidents/${encodeURIComponent(id)}/investigate`, { method: 'POST' })
export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : 'Something went wrong. Please try again.'
