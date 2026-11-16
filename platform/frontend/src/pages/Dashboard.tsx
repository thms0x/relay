import {
  Activity,
  ArrowDownWideNarrow,
  ArrowRight,
  Box,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Filter,
  RefreshCw,
  Search,
  TriangleAlert,
  X,
} from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { errorMessage, listIncidents } from '../api/client'
import { useResource } from '../hooks/use-resource'
import { ActivityChart } from '../components/ActivityChart'
import { Badge, EmptyState, ErrorState, LoadingState } from '../components/ui'
import {
  displayValue,
  filterIncidents,
  formatDate,
  fullDate,
  groupIncidents,
  periods,
  timeOnly,
} from '../lib/incidents'
import type { Filters, Period } from '../lib/incidents'

export function Dashboard() {
  const { data, error, loading, reload } = useResource(listIncidents)
  const [params, setParams] = useSearchParams()
  const [now, setNow] = useState(Date.now)
  const [visible, setVisible] = useState(50)
  useEffect(() => {
    document.title = 'Investigations · SentinelOps Lite'
  }, [])
  const period = params.get('period') || 'all'
  const filters: Filters = {
    status: params.get('status') || '',
    severity: params.get('severity') || '',
    service: params.get('service') || '',
    search: params.get('q') || '',
    period: Object.hasOwn(periods, period) ? (period as Period) : 'all',
  }
  function change(key: string, value: string) {
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous)
        if (value) next.set(key, value)
        else next.delete(key)
        return next
      },
      { replace: true },
    )
    setNow(Date.now())
    setVisible(50)
  }
  const incidents = data || []
  const filtered = filterIncidents(incidents, filters, now)
  const statuses = [...new Set(['open', 'resolved', ...incidents.map((item) => item.status)])]
  const severities = [...new Set(incidents.map((item) => item.severity))].sort()
  const services = [...new Set(incidents.map((item) => item.service))].sort()
  const hasFilters =
    filters.status ||
    filters.severity ||
    filters.service ||
    filters.search ||
    filters.period !== 'all'
  const clear = () => {
    setParams({})
    setVisible(50)
    setNow(Date.now())
  }
  const stats = [
    {
      label: 'Total incidents',
      value: filtered.length,
      icon: Activity,
      tone: 'mint',
      note: 'In this view',
    },
    {
      label: 'Open',
      value: filtered.filter((item) => item.status === 'open').length,
      icon: TriangleAlert,
      tone: 'lime',
      note: 'Awaiting resolution',
    },
    {
      label: 'Resolved',
      value: filtered.filter((item) => item.status === 'resolved').length,
      icon: CheckCircle2,
      tone: 'green',
      note: 'Alerts resolved',
    },
    {
      label: 'Services',
      value: new Set(filtered.map((item) => item.service)).size,
      icon: Box,
      tone: 'blue',
      note: 'Across these incidents',
    },
  ]
  return (
    <div className="page dashboard-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">
            <span className="eyebrow-dot" />
            YOUR ON-CALL, IN FOCUS
          </div>
          <h1>Investigations</h1>
          <p>From the first alert to a clearer picture. Investigate with your telemetry.</p>
        </div>
        <button
          className="button button-secondary"
          disabled={loading}
          onClick={() => {
            setNow(Date.now())
            reload()
          }}
        >
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} />
          Refresh
        </button>
      </div>
      {loading ? (
        <div className="panel">
          <LoadingState />
        </div>
      ) : error ? (
        <ErrorState message={errorMessage(error)} retry={reload} />
      ) : (
        <>
          <div className="stats-grid">
            {stats.map(({ label, value, icon: Icon, tone, note }) => (
              <section
                key={label}
                className={`stat-card stat-${tone}`}
                aria-label={`${label}: ${value}`}
              >
                <div className="stat-icon">
                  <Icon size={20} strokeWidth={1.8} />
                </div>
                <div>
                  <div className="stat-value">{value.toLocaleString()}</div>
                  <h2>{label}</h2>
                </div>
                <span className="stat-note">{note}</span>
              </section>
            ))}
          </div>
          <ActivityChart incidents={filtered} period={filters.period} now={now} />
          <section className="incident-section" aria-labelledby="list-heading">
            <div className="list-heading">
              <h2 id="list-heading">
                All incidents <span className="count-pill">{filtered.length}</span>
              </h2>
              <span className="sort-label">
                <ArrowDownWideNarrow size={14} />
                Newest first
              </span>
            </div>
            <div className="filter-toolbar">
              <label className="search-field">
                <Search size={16} />
                <input
                  aria-label="Search incidents"
                  placeholder="Search incidents…"
                  value={filters.search}
                  onChange={(event) => change('q', event.target.value)}
                />
                {filters.search && (
                  <button aria-label="Clear search" onClick={() => change('q', '')}>
                    <X size={14} />
                  </button>
                )}
              </label>
              <div className="select-filters">
                <label className="select-field">
                  <Filter size={14} />
                  <select
                    aria-label="Status"
                    value={filters.status}
                    onChange={(event) => change('status', event.target.value)}
                  >
                    <option value="">All statuses</option>
                    {statuses.map((status) => (
                      <option key={status} value={status}>
                        {displayValue(status)}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={13} />
                </label>
                <label className="select-field">
                  <select
                    aria-label="Severity"
                    value={filters.severity}
                    onChange={(event) => change('severity', event.target.value)}
                  >
                    <option value="">All severities</option>
                    {severities.map((severity) => (
                      <option key={severity} value={severity}>
                        {displayValue(severity)}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={13} />
                </label>
                <label className="select-field">
                  <Box size={14} />
                  <select
                    aria-label="Service"
                    value={filters.service}
                    onChange={(event) => change('service', event.target.value)}
                  >
                    <option value="">All services</option>
                    {services.map((service) => (
                      <option key={service}>{service}</option>
                    ))}
                  </select>
                  <ChevronDown size={13} />
                </label>
                <label className="select-field">
                  <CalendarDays size={14} />
                  <select
                    aria-label="Time period"
                    value={filters.period}
                    onChange={(event) => change('period', event.target.value)}
                  >
                    {Object.entries(periods).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={13} />
                </label>
              </div>
            </div>
            {hasFilters && (
              <div className="filter-summary" role="status">
                <span>
                  {filtered.length} of {incidents.length} incidents match your filters
                </span>
                <button className="text-button" onClick={clear}>
                  Clear filters <X size={12} />
                </button>
              </div>
            )}
            {filtered.length ? (
              <div className="incident-list">
                {groupIncidents(filtered.slice(0, visible)).map(([date, items]) => (
                  <section className="date-group" key={date}>
                    <h3>
                      {date === formatDate(now, { weekday: 'short' }) && <span>Today · </span>}
                      {date}
                      <span className="date-count">{items.length}</span>
                    </h3>
                    {items.map((incident) => (
                      <Link
                        className="incident-row"
                        key={incident.id}
                        to={`/incidents/${incident.id}`}
                        state={{ backSearch: params.toString() }}
                      >
                        <time
                          className="row-time"
                          dateTime={incident.created_at}
                          title={fullDate(incident.created_at)}
                        >
                          {timeOnly(incident.created_at)}
                          <span>UTC</span>
                        </time>
                        <div
                          className={`incident-icon ${incident.status === 'resolved' ? 'incident-icon-resolved' : ''}`}
                        >
                          {incident.status === 'resolved' ? (
                            <CheckCircle2 size={19} />
                          ) : (
                            <TriangleAlert size={19} />
                          )}
                        </div>
                        <div className="incident-main">
                          <h4>{incident.title}</h4>
                          {incident.summary && <p>{incident.summary}</p>}
                          <div className="row-chips">
                            <Badge kind="service" value={incident.service} />
                            <Badge kind="severity" value={incident.severity} />
                            <Badge kind="status" value={incident.status} />
                          </div>
                        </div>
                        <ChevronRight className="row-arrow" size={18} />
                      </Link>
                    ))}
                  </section>
                ))}
              </div>
            ) : (
              <div className="panel">
                <EmptyState
                  title={hasFilters ? 'No incidents match your filters' : 'A clear place to start'}
                  action={
                    hasFilters ? (
                      <button className="button button-secondary mt-5" onClick={clear}>
                        Clear filters <ArrowRight size={14} />
                      </button>
                    ) : undefined
                  }
                >
                  {hasFilters
                    ? 'Try another time period, service, or search term.'
                    : 'Incidents will appear here when SentinelOps receives a monitoring alert.'}
                </EmptyState>
              </div>
            )}
            {filtered.length > visible && (
              <div className="load-more">
                <button
                  className="button button-secondary"
                  onClick={() => setVisible((count) => count + 50)}
                >
                  Show more incidents <ChevronDown size={15} />
                </button>
              </div>
            )}
            <div className="list-footer">
              <span>
                Showing {Math.min(visible, filtered.length)} of {filtered.length} incidents
              </span>
              <span>Activity based on incident creation time</span>
            </div>
          </section>
        </>
      )}
    </div>
  )
}
