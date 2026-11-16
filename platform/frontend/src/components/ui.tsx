import { AlertCircle, Box, Check, CheckCircle2, Copy, LoaderCircle, SearchX } from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { displayValue, fullDate } from '../lib/alerts'

export function Badge({
  value,
  kind = 'neutral',
}: {
  value: string
  kind?: 'status' | 'severity' | 'service' | 'neutral'
}) {
  const tone =
    kind === 'status'
      ? {
          firing: 'amber',
          resolved: 'green',
          queued: 'blue',
          running: 'amber',
          completed: 'green',
          failed: 'red',
        }[value] || 'neutral'
      : kind === 'severity'
        ? {
            critical: 'red',
            high: 'orange',
            warning: 'amber',
            medium: 'amber',
            low: 'blue',
            info: 'blue',
          }[value.toLowerCase()] || 'neutral'
        : 'neutral'
  return (
    <span className={`badge badge-${tone}`}>
      {kind === 'service' ? (
        <Box size={12} />
      ) : kind === 'status' && value === 'resolved' ? (
        <CheckCircle2 size={12} />
      ) : (
        <span className="badge-dot" />
      )}
      {kind === 'service' ? value : displayValue(value)}
    </span>
  )
}

export function Timestamp({ value }: { value?: string | null }) {
  return value ? <time dateTime={value}>{fullDate(value)}</time> : <span>Not provided</span>
}

export function LoadingState({ label = 'Loading alerts…' }: { label?: string }) {
  return (
    <div className="loading-state" role="status">
      <LoaderCircle size={22} className="animate-spin" />
      <span>{label}</span>
    </div>
  )
}

export function ErrorState({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="error-state" role="alert">
      <AlertCircle size={22} />
      <div>
        <h2>Unable to complete the request</h2>
        <p>{message}</p>
        {retry && (
          <button className="button button-secondary mt-4" onClick={retry}>
            Try again
          </button>
        )}
      </div>
    </div>
  )
}

export function EmptyState({
  title,
  children,
  action,
}: {
  title: string
  children: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="empty-state">
      <div className="empty-icon">
        <SearchX size={25} />
      </div>
      <h2>{title}</h2>
      <p>{children}</p>
      {action}
    </div>
  )
}

export function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [status, setStatus] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setStatus('Copied')
    } catch {
      setStatus('Copy unavailable — select the text to copy')
    }
  }
  return (
    <span className="copy-control">
      <button
        type="button"
        className="button button-quiet"
        onClick={() => void copy()}
        aria-label={label}
      >
        {status === 'Copied' ? <Check size={14} /> : <Copy size={14} />}
        <span>{status === 'Copied' ? 'Copied' : label}</span>
      </button>
      <span className="sr-only" role="status">
        {status}
      </span>
    </span>
  )
}
