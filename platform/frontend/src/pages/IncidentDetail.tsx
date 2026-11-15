import {
  ArrowLeft,
  Box,
  CalendarDays,
  ChartNoAxesCombined,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  Clock3,
  FileText,
  Fingerprint,
  LoaderCircle,
  ScanLine,
  Sparkles,
  TriangleAlert,
} from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { errorMessage, getIncident } from '../api/client'
import type { Incident } from '../api/types'
import { Badge, CopyButton, ErrorState, LoadingState, Timestamp } from '../components/ui'
import { MetricEvidence } from '../components/MetricEvidence'
import { Report } from '../components/Report'
import { useResource } from '../hooks/use-resource'
import { useInvestigations } from '../state/investigations'

const tabs = [
  { id: 'investigation', label: 'Investigation', icon: Sparkles },
  { id: 'alert', label: 'Alert details', icon: FileText },
  { id: 'evidence', label: 'Metric evidence', icon: ChartNoAxesCombined },
] as const

function Metadata({ title, values }: { title: string; values?: Record<string, string> | null }) {
  return (
    <section className="panel metadata-panel">
      <h2>{title}</h2>
      {values && Object.keys(values).length ? (
        <dl className="metadata-list">
          {Object.entries(values).map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="muted">No {title.toLowerCase()} were provided with this alert.</p>
      )}
    </section>
  )
}
function AlertDetails({ incident }: { incident: Incident }) {
  return (
    <div className="space-y-4">
      <section className="panel metadata-panel">
        <h2>Original alert</h2>
        <p className="alert-summary">
          {incident.summary || 'No summary was provided with this alert.'}
        </p>
        <dl className="metadata-list">
          <div>
            <dt>Alert fingerprint</dt>
            <dd>
              <code>{incident.alert_fingerprint}</code>
            </dd>
          </div>
          <div>
            <dt>Alert started</dt>
            <dd>
              <Timestamp value={incident.alert_started_at} />
            </dd>
          </div>
          <div>
            <dt>Incident created</dt>
            <dd>
              <Timestamp value={incident.created_at} />
            </dd>
          </div>
        </dl>
      </section>
      <Metadata title="Labels" values={incident.alert_labels} />
      <Metadata title="Annotations" values={incident.alert_annotations} />
    </div>
  )
}

function IncidentContent({ id }: { id: string }) {
  const load = useCallback((signal: AbortSignal) => getIncident(id, signal), [id])
  const { data: incident, error, loading, reload } = useResource(load)
  const { investigations, investigate } = useInvestigations()
  const state = investigations[id]
  const [tab, setTab] = useState<(typeof tabs)[number]['id']>('investigation')
  const location = useLocation()
  const backSearch: unknown = location.state?.backSearch
  const backUrl = `/incidents${typeof backSearch === 'string' && backSearch ? `?${backSearch}` : ''}`
  useEffect(() => {
    document.title = `${incident?.title || 'Incident'} · SentinelOps Lite`
  }, [incident?.title])
  const run = () => {
    setTab('investigation')
    void investigate(id)
  }
  return (
    <div className="page detail-page">
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <Link to={backUrl}>Investigations</Link>
        <ChevronRight size={13} />
        <span>INC-{id.slice(0, 8)}</span>
      </nav>
      {loading ? (
        <div className="panel">
          <LoadingState label="Loading incident…" />
        </div>
      ) : error ? (
        <>
          <ErrorState message={errorMessage(error)} retry={reload} />
          <Link className="button button-secondary mt-5" to={backUrl}>
            <ArrowLeft size={15} />
            Back to investigations
          </Link>
        </>
      ) : (
        incident && (
          <>
            <div className="detail-heading">
              <div
                className={`detail-symbol ${incident.status === 'resolved' ? 'detail-symbol-resolved' : ''}`}
              >
                {incident.status === 'resolved' ? (
                  <CheckCircle2 size={25} />
                ) : (
                  <TriangleAlert size={25} />
                )}
              </div>
              <div className="detail-title">
                <h1>{incident.title}</h1>
                <p>
                  Incident ID <span>{incident.id}</span>
                </p>
              </div>
              <button
                className="button button-primary investigate-button"
                disabled={state?.pending}
                onClick={run}
              >
                {state?.pending ? (
                  <LoaderCircle className="animate-spin" size={16} />
                ) : (
                  <Sparkles size={16} />
                )}
                {state?.pending
                  ? 'Investigating…'
                  : state?.result
                    ? 'Investigate again'
                    : 'Investigate'}
              </button>
            </div>
            <div className="detail-metadata">
              <Badge kind="service" value={incident.service} />
              <Badge kind="severity" value={incident.severity} />
              <Badge kind="status" value={incident.status} />
              <span className="metadata-divider" />
              <span className="date-chip">
                <Clock3 size={13} />
                Alert started <Timestamp value={incident.alert_started_at} />
              </span>
              <span className="date-chip">
                <CalendarDays size={13} />
                Created <Timestamp value={incident.created_at} />
              </span>
            </div>
            <div className="detail-tabs" role="tablist" aria-label="Incident views">
              {tabs.map(({ id: tabId, label, icon: Icon }, index) => (
                <button
                  key={tabId}
                  id={`tab-${tabId}`}
                  role="tab"
                  aria-selected={tab === tabId}
                  aria-controls={`panel-${tabId}`}
                  tabIndex={tab === tabId ? 0 : -1}
                  onClick={() => setTab(tabId)}
                  onKeyDown={(event) => {
                    const next =
                      event.key === 'ArrowRight'
                        ? (index + 1) % tabs.length
                        : event.key === 'ArrowLeft'
                          ? (index + tabs.length - 1) % tabs.length
                          : event.key === 'Home'
                            ? 0
                            : event.key === 'End'
                              ? tabs.length - 1
                              : undefined
                    if (next !== undefined) {
                      event.preventDefault()
                      setTab(tabs[next].id)
                      document.getElementById(`tab-${tabs[next].id}`)?.focus()
                    }
                  }}
                >
                  <Icon size={15} />
                  {label}
                  {tabId === 'evidence' && state?.result && (
                    <span className="tab-count">
                      {Object.keys(state.result.baseline.metrics).length}
                    </span>
                  )}
                </button>
              ))}
            </div>
            <div className="detail-grid">
              <div
                id={`panel-${tab}`}
                role="tabpanel"
                aria-labelledby={`tab-${tab}`}
                tabIndex={0}
                className="detail-content"
              >
                {tab === 'investigation' && (
                  <div className="space-y-4">
                    {state?.pending && (
                      <div className="investigation-banner banner-running" role="status">
                        <div className="banner-icon">
                          <LoaderCircle size={21} className="animate-spin" />
                        </div>
                        <div>
                          <h2>Investigating this incident</h2>
                          <p>
                            Analyzing historical metrics, available traces, and alert context. This
                            may take a few minutes.
                          </p>
                          <p className="banner-note">
                            You can browse other incidents. Keep this tab open to receive the
                            report.
                          </p>
                        </div>
                      </div>
                    )}
                    {state?.error && <ErrorState message={state.error} retry={run} />}
                    {state?.result && !state.pending && !state.error && (
                      <div className="investigation-banner banner-complete" role="status">
                        <div className="banner-icon">
                          <CheckCircle2 size={21} />
                        </div>
                        <div>
                          <h2>Investigation complete</h2>
                          <p>
                            Your report is ready. Explore the findings and their supporting
                            evidence.
                          </p>
                        </div>
                        <span className="completed-tag">Report ready</span>
                      </div>
                    )}
                    {state?.result ? (
                      <Report
                        analysis={state.result.analysis}
                        incidentId={id}
                        previous={Boolean(state.pending || state.error)}
                      />
                    ) : !state?.pending && !state?.error ? (
                      <section className="investigate-empty">
                        <div className="investigate-art" aria-hidden="true">
                          <span className="art-orbit" />
                          <div className="art-main">
                            <ScanLine size={34} strokeWidth={1.35} />
                          </div>
                          <span className="art-spark">
                            <Sparkles size={15} />
                          </span>
                        </div>
                        <span className="eyebrow">A CLEARER PICTURE STARTS HERE</span>
                        <h2>Let’s investigate.</h2>
                        <p>
                          Connect the alert to the evidence. SentinelOps analyzes historical
                          telemetry to help explain what happened.
                        </p>
                        <button className="button button-primary" onClick={run}>
                          <Sparkles size={16} />
                          Investigate incident
                        </button>
                        <div className="investigation-capabilities">
                          <span>
                            <ChartNoAxesCombined size={14} />
                            Metric evidence
                          </span>
                          <span>
                            <ScanLine size={14} />
                            Available traces
                          </span>
                          <span>
                            <FileText size={14} />
                            Written findings
                          </span>
                        </div>
                      </section>
                    ) : null}
                    {state?.result && (
                      <p className="session-note">
                        This report is available for this session. Download it before refreshing or
                        closing the tab.
                      </p>
                    )}
                  </div>
                )}
                {tab === 'alert' && <AlertDetails incident={incident} />}
                {tab === 'evidence' && <MetricEvidence baseline={state?.result?.baseline} />}
              </div>
              <aside className="context-sidebar" aria-label="Incident context">
                <section className="context-card">
                  <h2>
                    <Box size={16} />
                    Incident context
                  </h2>
                  <dl>
                    <div>
                      <dt>Service</dt>
                      <dd>{incident.service}</dd>
                    </div>
                    <div>
                      <dt>Severity</dt>
                      <dd>
                        <Badge kind="severity" value={incident.severity} />
                      </dd>
                    </div>
                    <div>
                      <dt>Status</dt>
                      <dd>
                        <Badge kind="status" value={incident.status} />
                      </dd>
                    </div>
                  </dl>
                  <div className="context-summary">
                    <h3>Alert summary</h3>
                    <p>{incident.summary || 'No summary provided.'}</p>
                  </div>
                  <div className="fingerprint-block">
                    <h3>
                      <Fingerprint size={13} />
                      Fingerprint
                    </h3>
                    <code>{incident.alert_fingerprint}</code>
                    <CopyButton text={incident.alert_fingerprint} label="Copy fingerprint" />
                  </div>
                </section>
                <div className="context-tip">
                  <CircleHelp size={16} />
                  <p>
                    An investigation explains the evidence. Incident status updates when the
                    monitoring alert resolves.
                  </p>
                </div>
              </aside>
            </div>
          </>
        )
      )}
    </div>
  )
}

export function IncidentDetail() {
  const { id = '' } = useParams()
  return <IncidentContent id={id} key={id} />
}
