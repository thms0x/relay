import { ChartNoAxesColumnIncreasing } from 'lucide-react'
import type { Incident } from '../api/types'
import { activityBins, formatDate, fullDate } from '../lib/incidents'
import type { Period } from '../lib/incidents'

export function ActivityChart({
  incidents,
  period,
  now,
}: {
  incidents: Incident[]
  period: Period
  now: number
}) {
  const bins = activityBins(incidents, period, now)
  const max = Math.max(1, ...bins.map((bin) => bin.count))
  const lastActive = bins.findLastIndex((bin) => bin.count > 0)
  const shortRange = bins.at(-1)!.end - bins[0].start <= 86_400_000
  const label = (time: number) =>
    formatDate(
      time,
      shortRange
        ? { hour: '2-digit', minute: '2-digit', year: undefined, hour12: false }
        : { year: undefined },
    )
  return (
    <section className="activity-panel" aria-labelledby="activity-title">
      <div className="activity-heading">
        <h2 id="activity-title">
          <ChartNoAxesColumnIncreasing size={15} />
          Incident activity
        </h2>
        <span>
          <span className="legend-dot" />
          Incidents created
        </span>
      </div>
      <figure
        aria-label={`${incidents.length} incidents across ${bins.length} equal time intervals. Peak: ${max === 1 && !incidents.length ? 0 : max} per interval.`}
      >
        <div className="histogram" aria-hidden="true">
          {bins.map((bin, i) => (
            <div
              className="bar-track"
              key={bin.start}
              title={`${fullDate(bin.start)} – ${fullDate(bin.end)}: ${bin.count} incident${bin.count === 1 ? '' : 's'}`}
            >
              <span
                className={`bar ${i === lastActive ? 'bar-latest' : ''}`}
                style={{ height: `${(bin.count / max) * 100}%` }}
              />
            </div>
          ))}
        </div>
        <figcaption className="chart-axis">
          <span>{label(bins[0].start)}</span>
          <span>{label(bins[16].start)}</span>
          <span>{label(bins[32].start)}</span>
          <span>{label(bins.at(-1)!.end)}</span>
        </figcaption>
      </figure>
      <details className="chart-data">
        <summary>View activity counts</summary>
        <div className="table-scroll">
          <table>
            <caption className="sr-only">
              Incident activity by creation time; intervals include their start and exclude their
              end, except the final interval.
            </caption>
            <thead>
              <tr>
                <th>Interval start (UTC)</th>
                <th>Interval end (UTC)</th>
                <th>Incidents</th>
              </tr>
            </thead>
            <tbody>
              {bins.map((bin) => (
                <tr key={bin.start}>
                  <td>{fullDate(bin.start)}</td>
                  <td>{fullDate(bin.end)}</td>
                  <td>{bin.count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  )
}
