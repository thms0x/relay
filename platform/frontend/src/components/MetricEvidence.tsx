import { ChartNoAxesCombined, Code2 } from 'lucide-react'
import type { Investigation } from '../api/types'
import { fullDate } from '../lib/incidents'
import { CopyButton, EmptyState } from './ui'

export function MetricEvidence({ baseline }: { baseline?: Investigation['baseline'] }) {
  if (!baseline)
    return (
      <div className="panel">
        <EmptyState title="Evidence starts with an investigation">
          Run an investigation to inspect the historical metric queries and samples returned by
          SentinelOps.
        </EmptyState>
      </div>
    )
  return (
    <div className="evidence-content">
      <div className="evidence-heading">
        <ChartNoAxesCombined size={19} />
        <div>
          <h2>Historical metric evidence</h2>
          <p>
            {fullDate(baseline.window_start)} — {fullDate(baseline.window_end)}
          </p>
        </div>
      </div>
      {!Object.keys(baseline.metrics).length && (
        <div className="panel">
          <EmptyState title="No baseline metrics returned">
            The investigation did not include metric evidence.
          </EmptyState>
        </div>
      )}
      {Object.entries(baseline.metrics).map(([name, metric]) => (
        <section className="panel metric-panel" key={name}>
          <div className="metric-title">
            <h3>{name.replaceAll('_', ' ')}</h3>
            <CopyButton text={metric.query} label="Copy query" />
          </div>
          <div className="query-label">
            <Code2 size={13} />
            Executed PromQL
          </div>
          <pre tabIndex={0}>{metric.query}</pre>
          {!metric.series.length ? (
            <p className="no-samples">
              This query returned no samples. Missing data does not establish service health.
            </p>
          ) : (
            metric.series.map((series, index) => (
              <details className="metric-series" key={index}>
                <summary>
                  {series.values.length} samples
                  {Object.keys(series.metric).length
                    ? ` · ${JSON.stringify(series.metric)}`
                    : ` · Series ${index + 1}`}
                </summary>
                <div
                  className="table-scroll"
                  tabIndex={0}
                  role="region"
                  aria-label={`${name} samples`}
                >
                  <table>
                    <thead>
                      <tr>
                        <th>Time (UTC)</th>
                        <th>Raw value</th>
                      </tr>
                    </thead>
                    <tbody>
                      {series.values.map(([time, value], i) => (
                        <tr key={`${time}-${i}`}>
                          <td>{fullDate(time * 1000)}</td>
                          <td>
                            <code>{value}</code>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            ))
          )}
        </section>
      ))}
      <p className="evidence-note">
        Values are shown as returned by Prometheus. Interpret units using each query; rates, ratios,
        and percentages are distinct.
      </p>
    </div>
  )
}
