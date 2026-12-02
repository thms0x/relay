import { useCallback, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  createInvestigation,
  errorMessage,
  getEvidence,
  getInvestigation,
  getRun,
  listAlerts,
  listInvestigations,
  listRuns,
  startRun,
} from '../api/client'
import { Badge, EmptyState, ErrorState, LoadingState, Timestamp } from '../components/ui'
import { MetricEvidence } from '../components/MetricEvidence'
import { Report } from '../components/Report'
import { useResource } from '../hooks/use-resource'
import { usePollingResource } from '../hooks/use-polling-resource'
import { baselinesFromEvidence, defaultWindow } from '../lib/investigations'

export function Investigations() {
  const { data, error, loading } = usePollingResource(listInvestigations)
  return (
    <div className="page">
      <div className="page-heading">
        <div>
          <h1>Investigations</h1>
          <p>
            New firing alerts start investigations automatically. Follow each run and its evidence
            here.
          </p>
        </div>
        <Link to="/investigations/new" className="button button-primary">
          New manual investigation
        </Link>
      </div>
      {Boolean(error) && <ErrorState message={errorMessage(error)} />}
      {loading ? (
        <LoadingState label="Loading investigations…" />
      ) : !data?.length ? (
        <section className="panel">
          <EmptyState title="Waiting for an alert">
            New firing alerts appear here automatically. You can also start a manual investigation.
          </EmptyState>
        </section>
      ) : (
        <div className="alert-list">
          {data.map((item) => (
            <Link className="alert-row" to={`/investigations/${item.id}`} key={item.id}>
              <div className="alert-main">
                <h2>{item.title}</h2>
                <p>
                  Created <Timestamp value={item.created_at} />
                </p>
              </div>
              <Badge kind="status" value={item.latest_run?.status || 'queued'} />
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}

export function NewInvestigation() {
  const { data: alerts, error, loading, reload } = useResource(listAlerts)
  const [params] = useSearchParams()
  const [selected, setSelected] = useState(() => new Set(params.getAll('alert')))
  const [title, setTitle] = useState('')
  const [customStart, setStart] = useState<string | null>(null)
  const [customEnd, setEnd] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [submitError, setSubmitError] = useState<string>()
  const submission = useRef<{ body: string; key: string } | null>(null)
  const submitting = useRef(false)
  const navigate = useNavigate()
  const chosen = (alerts || []).filter((alert) => selected.has(alert.id))
  const window = defaultWindow(chosen)
  const start = customStart ?? window?.window_start.slice(0, 19) ?? ''
  const end = customEnd ?? window?.window_end.slice(0, 19) ?? ''
  const duration = Date.parse(`${end}Z`) - Date.parse(`${start}Z`)
  const valid = chosen.length > 0 && duration > 0 && duration <= 86_400_000
  async function submit(event: React.SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!valid || submitting.current) return
    submitting.current = true
    setPending(true)
    setSubmitError(undefined)
    const payload = {
      alert_ids: chosen.map((alert) => alert.id).sort(),
      ...(title.trim() ? { title: title.trim() } : {}),
      window_start: new Date(`${start}Z`).toISOString(),
      window_end: new Date(`${end}Z`).toISOString(),
    }
    const body = JSON.stringify(payload)
    if (submission.current?.body !== body) submission.current = { body, key: crypto.randomUUID() }
    try {
      const result = await createInvestigation(payload, submission.current.key)
      navigate(`/investigations/${result.id}`)
    } catch (error) {
      setSubmitError(errorMessage(error))
    } finally {
      submitting.current = false
      setPending(false)
    }
  }
  return (
    <div className="page">
      <div className="page-heading">
        <div>
          <h1>New manual investigation</h1>
          <p>
            Choose alerts and a custom observation window. Relay already investigates new firing
            alerts automatically.
          </p>
        </div>
      </div>
      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={errorMessage(error)} retry={reload} />
      ) : (
        <form className="investigation-form" onSubmit={(event) => void submit(event)}>
          <section className="panel metadata-panel">
            <h2>Relevant alerts</h2>
            {!alerts?.length && <p>No alerts have been received yet.</p>}
            <div className="alert-selection">
              {alerts?.map((alert) => (
                <label key={alert.id} className="alert-option">
                  <input
                    type="checkbox"
                    checked={selected.has(alert.id)}
                    onChange={() =>
                      setSelected((previous) => {
                        const next = new Set(previous)
                        if (next.has(alert.id)) next.delete(alert.id)
                        else next.add(alert.id)
                        return next
                      })
                    }
                    disabled={pending}
                  />
                  <span>
                    <strong>{alert.title}</strong>
                    <span className="muted">
                      {alert.service} · {alert.status} ·{' '}
                      <Timestamp value={alert.started_at || alert.created_at} />
                    </span>
                  </span>
                </label>
              ))}
            </div>
            <p className="muted">
              {chosen.length} selected. Alerts can be included in more than one investigation.
            </p>
          </section>
          <section className="panel metadata-panel">
            <h2>Investigation details</h2>
            <label className="form-field">
              Title (optional)
              <input
                value={title}
                maxLength={255}
                disabled={pending}
                onChange={(event) => setTitle(event.target.value)}
              />
            </label>
            <div className="window-fields">
              <label className="form-field">
                Window start (UTC)
                <input
                  type="datetime-local"
                  step="1"
                  required
                  value={start}
                  disabled={pending}
                  onChange={(event) => setStart(event.target.value)}
                />
              </label>
              <label className="form-field">
                Window end (UTC)
                <input
                  type="datetime-local"
                  step="1"
                  required
                  value={end}
                  disabled={pending}
                  onChange={(event) => setEnd(event.target.value)}
                />
              </label>
            </div>
            <p className="muted">
              All selected services use this shared window. Maximum duration: 24 hours.
            </p>
            {chosen.length > 0 && !valid && (
              <p role="alert">Choose a positive observation window of at most 24 hours.</p>
            )}
            <button
              type="button"
              className="button button-secondary"
              disabled={pending || !chosen.length}
              onClick={() => {
                setStart(null)
                setEnd(null)
              }}
            >
              Use alert time window
            </button>
          </section>
          {submitError && <ErrorState message={submitError} />}
          <button type="submit" className="button button-primary" disabled={!valid || pending}>
            {pending ? 'Queuing investigation…' : 'Start investigation'}
          </button>
        </form>
      )}
    </div>
  )
}

function CaseContent({ id }: { id: string }) {
  const loadCase = useCallback((signal: AbortSignal) => getInvestigation(id, signal), [id])
  const loadRuns = useCallback((signal: AbortSignal) => listRuns(id, signal), [id])
  const details = useResource(loadCase)
  const runs = usePollingResource(loadRuns)
  const [params, setParams] = useSearchParams()
  const selected = params.get('run') || runs.data?.[0]?.id || ''
  const summary = runs.data?.find((run) => run.id === selected)
  const loadRun = useCallback(
    (signal: AbortSignal) => (selected ? getRun(id, selected, signal) : Promise.resolve(null)),
    [id, selected],
  )
  const loadEvidence = useCallback(
    (signal: AbortSignal) => (selected ? getEvidence(id, selected, signal) : Promise.resolve([])),
    [id, selected],
  )
  const run = useResource(loadRun, summary?.status)
  const evidence = useResource(loadEvidence, `${summary?.status}:${summary?.heartbeat_at}`)
  const [pending, setPending] = useState(false)
  const [submitError, setSubmitError] = useState<string>()
  const [queuedRun, setQueuedRun] = useState<string | null>(null)
  const key = useRef<string | null>(null)
  const submitting = useRef(false)
  const active =
    runs.data?.some((item) => item.status === 'queued' || item.status === 'running') ||
    Boolean(queuedRun && !runs.data?.some((item) => item.id === queuedRun))
  async function rerun() {
    if (submitting.current) return
    submitting.current = true
    setPending(true)
    setSubmitError(undefined)
    key.current ??= crypto.randomUUID()
    try {
      const result = await startRun(id, key.current)
      setParams({ run: result.id })
      setQueuedRun(result.id)
      key.current = null
    } catch (error) {
      setSubmitError(errorMessage(error))
    } finally {
      submitting.current = false
      setPending(false)
    }
  }
  if (details.loading)
    return (
      <div className="page">
        <LoadingState label="Loading investigation…" />
      </div>
    )
  if (details.error || !details.data)
    return (
      <div className="page">
        <ErrorState message={errorMessage(details.error)} retry={details.reload} />
      </div>
    )
  const item = details.data
  return (
    <div className="page detail-page">
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <Link to="/investigations">Investigations</Link>
        <span> / Case details</span>
      </nav>
      <div className="page-heading">
        <div>
          <h1>{item.title}</h1>
          <p>
            <Timestamp value={item.window_start} /> — <Timestamp value={item.window_end} />
          </p>
        </div>
        <button
          className="button button-primary"
          disabled={pending || active || !runs.data}
          onClick={() => void rerun()}
        >
          {pending ? 'Queuing run…' : 'Run again'}
        </button>
      </div>
      {submitError && <ErrorState message={submitError} />}
      {Boolean(runs.error) && <ErrorState message={errorMessage(runs.error)} />}
      <section className="panel metadata-panel">
        <h2>Linked alerts</h2>
        <ul>
          {item.alerts.map((alert) => (
            <li key={alert.id}>
              <Link to={`/alerts/${alert.id}`}>{alert.title}</Link> · {alert.service} ·{' '}
              <Badge value={alert.status} kind="status" />
            </li>
          ))}
        </ul>
      </section>
      <section className="panel metadata-panel">
        <h2>Run history</h2>
        {runs.loading ? (
          <LoadingState label="Loading runs…" />
        ) : (
          <label className="form-field">
            Selected run
            <select value={selected} onChange={(event) => setParams({ run: event.target.value })}>
              {runs.data?.map((item) => (
                <option key={item.id} value={item.id}>
                  Run {item.number} · {item.status}
                </option>
              ))}
            </select>
          </label>
        )}
        {summary && (
          <div className="detail-metadata">
            <Badge value={summary.status} kind="status" />
            <Timestamp value={summary.created_at} />
            {summary.model && <span>{summary.model}</span>}
          </div>
        )}
      </section>
      {(summary?.status === 'queued' || summary?.status === 'running') && (
        <div className="investigation-banner banner-running" role="status">
          <div>
            <h2>
              {summary.status === 'queued' ? 'Investigation queued' : 'Investigation running'}
            </h2>
            <p>You can leave this page or close the browser. Progress and evidence are saved.</p>
          </div>
        </div>
      )}
      {summary?.error && (
        <div role="alert" className="error-state">
          <p>{summary.error.message} Collected evidence remains available below.</p>
        </div>
      )}
      {Boolean(run.error) && <ErrorState message={errorMessage(run.error)} retry={run.reload} />}
      {run.data?.analysis && (
        <Report analysis={run.data.analysis} runId={run.data.id} previous={false} />
      )}
      {run.data?.usage && (
        <section className="panel metadata-panel">
          <h2>Model usage</h2>
          <dl className="metadata-list">
            {Object.entries(run.data.usage).map(([key, value]) => (
              <div key={key}>
                <dt>{key.replaceAll('_', ' ')}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      <section className="panel metadata-panel">
        <h2>Saved evidence</h2>
        {Boolean(evidence.error) && (
          <ErrorState message={errorMessage(evidence.error)} retry={evidence.reload} />
        )}
        {evidence.loading ? (
          <LoadingState label="Loading evidence…" />
        ) : !evidence.data?.length ? (
          <p>No evidence has been collected yet.</p>
        ) : (
          <>
            <div className="space-y-4">
              {baselinesFromEvidence(evidence.data).map((baseline) => (
                <section key={baseline.service}>
                  <h3>{baseline.service}</h3>
                  <MetricEvidence baseline={baseline} />
                </section>
              ))}
            </div>
            <div className="evidence-steps">
              {evidence.data.map((step) => (
                <details key={step.id} className="evidence-step">
                  <summary>
                    {step.sequence}. {step.source} · {step.name}
                    {step.error ? ' · failed' : !step.finished_at ? ' · in progress' : ''}
                  </summary>
                  <p>
                    <Timestamp value={step.started_at} />
                  </p>
                  <h3>Arguments</h3>
                  <pre tabIndex={0} aria-label="Evidence arguments">
                    {JSON.stringify(step.arguments, null, 2)}
                  </pre>
                  <h3>{step.error ? 'Error' : 'Result'}</h3>
                  <pre tabIndex={0} aria-label="Evidence result">
                    {JSON.stringify(step.error || step.result, null, 2)}
                  </pre>
                </details>
              ))}
            </div>
          </>
        )}
      </section>
    </div>
  )
}
export function InvestigationDetailPage() {
  const { id = '' } = useParams()
  return <CaseContent id={id} key={id} />
}
