import { useCallback } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { getAlert, getAlertEvents, errorMessage } from '../api/client'
import { Badge, ErrorState, LoadingState, Timestamp } from '../components/ui'
import { useResource } from '../hooks/use-resource'

export function AlertDetail() {
  const { id = '' } = useParams()
  const location = useLocation()
  const search: unknown = location.state?.backSearch
  const load = useCallback(
    async (signal: AbortSignal) => {
      const [alert, events] = await Promise.all([getAlert(id, signal), getAlertEvents(id, signal)])
      return { alert, events }
    },
    [id],
  )
  const { data, loading, error, reload } = useResource(load)
  return (
    <div className="page detail-page">
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <Link to={`/alerts${typeof search === 'string' && search ? `?${search}` : ''}`}>
          Alerts
        </Link>
        <span> / Alert details</span>
      </nav>
      {loading ? (
        <LoadingState />
      ) : error ? (
        <ErrorState message={errorMessage(error)} retry={reload} />
      ) : (
        data && (
          <>
            <div className="page-heading">
              <div>
                <h1>{data.alert.title}</h1>
                <p>{data.alert.summary}</p>
              </div>
              <Link className="button button-primary" to={`/investigations/new?alert=${id}`}>
                Investigate alert
              </Link>
            </div>
            <div className="detail-metadata">
              <Badge value={data.alert.service} kind="service" />
              <Badge value={data.alert.severity} kind="severity" />
              <Badge value={data.alert.status} kind="status" />
            </div>
            <section className="panel metadata-panel">
              <h2>Original alert</h2>
              <dl className="metadata-list">
                <div>
                  <dt>Alert ID</dt>
                  <dd>{data.alert.id}</dd>
                </div>
                <div>
                  <dt>Fingerprint</dt>
                  <dd>{data.alert.fingerprint}</dd>
                </div>
                <div>
                  <dt>Alert started</dt>
                  <dd>
                    <Timestamp value={data.alert.started_at} />
                  </dd>
                </div>
                <div>
                  <dt>Alert ended</dt>
                  <dd>
                    <Timestamp value={data.alert.ended_at} />
                  </dd>
                </div>
                <div>
                  <dt>Resolution received</dt>
                  <dd>
                    <Timestamp value={data.alert.resolved_at} />
                  </dd>
                </div>
                <div>
                  <dt>First received</dt>
                  <dd>
                    <Timestamp value={data.alert.first_received_at} />
                  </dd>
                </div>
                <div>
                  <dt>Last received</dt>
                  <dd>
                    <Timestamp value={data.alert.last_received_at} />
                  </dd>
                </div>
              </dl>
            </section>
            {(['labels', 'annotations'] as const).map((field) => (
              <section className="panel metadata-panel" key={field}>
                <h2>{field === 'labels' ? 'Labels' : 'Annotations'}</h2>
                <dl className="metadata-list">
                  {Object.entries(data.alert[field] || {}).map(([key, value]) => (
                    <div key={key}>
                      <dt>{key}</dt>
                      <dd>{value}</dd>
                    </div>
                  ))}
                </dl>
              </section>
            ))}
            <section className="panel metadata-panel">
              <h2>Delivery history</h2>
              {data.events.length ? (
                <ol className="delivery-events">
                  {data.events.map((event) => (
                    <li key={event.id}>
                      <Timestamp value={event.received_at} /> · {event.status} ·{' '}
                      <strong>{event.outcome}</strong>
                    </li>
                  ))}
                </ol>
              ) : (
                <p>No historical delivery events were recorded.</p>
              )}
            </section>
          </>
        )
      )}
    </div>
  )
}
