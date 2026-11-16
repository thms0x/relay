import assert from 'node:assert/strict'
import test from 'node:test'
import { activityBins, filterAlerts, fullDate, groupAlerts, timestamp } from '../src/lib/alerts.ts'
import type { Filters } from '../src/lib/alerts.ts'
import { alert, alerts, now } from './fixtures.ts'

const filters: Filters = { period: 'all', status: '', severity: '', service: '', search: '' }
test('combines filters, searches case-insensitively, and orders newest first', () => {
  assert.deepEqual(
    filterAlerts(
      alerts,
      { ...filters, status: 'firing', severity: 'critical', search: 'ORDERS' },
      now,
    ),
    [alert],
  )
  assert.equal(filterAlerts(alerts, { ...filters, service: 'catalog-api' }, now).length, 2)
  assert.equal(filterAlerts([...alerts].reverse(), filters, now)[0].id, alert.id)
})
test('includes cutoff and now, excludes older and future records from rolling periods', () => {
  const input = [-86_400_001, -86_400_000, 0, 1].map((delta) => ({
    ...alert,
    created_at: new Date(now + delta).toISOString(),
  }))
  assert.equal(filterAlerts(input, { ...filters, period: '1' }, now).length, 2)
  assert.equal(filterAlerts(input, filters, now).length, 4)
})
test('naive timestamps are UTC and explicit offsets are preserved', () => {
  assert.equal(timestamp('2026-11-15T18:10:31'), timestamp('2026-11-15T18:10:31Z'))
  assert.equal(timestamp('2026-11-15T20:10:31+02:00'), timestamp('2026-11-15T18:10:31Z'))
  assert.match(fullDate(alert.created_at), /18:10:31 UTC/)
})
test('groups on UTC dates across local timezone boundaries', () => {
  const grouped = groupAlerts([{ ...alert, created_at: '2026-11-16T00:30:00+02:00' }, alert])
  assert.equal(grouped.length, 1)
  assert.equal(grouped[0][1].length, 2)
})
test('histogram conserves records including the last boundary and does not invent activity', () => {
  const input = [...alerts, { ...alert, created_at: new Date(now).toISOString() }]
  const bins = activityBins(input, 'all', now)
  assert.equal(bins.length, 48)
  assert.equal(
    bins.reduce((sum, bin) => sum + bin.count, 0),
    input.length,
  )
  assert.ok(bins.at(-1)!.count > 0)
  assert.equal(
    activityBins([], '7', now).reduce((sum, bin) => sum + bin.count, 0),
    0,
  )
})
test('custom severities remain searchable', () => {
  const custom = { ...alert, severity: 'custom' }
  assert.deepEqual(filterAlerts([custom], { ...filters, severity: 'custom' }, now), [custom])
})
