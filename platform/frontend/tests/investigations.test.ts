import assert from 'node:assert/strict'
import test from 'node:test'
import { defaultWindow, baselinesFromEvidence } from '../src/lib/investigations.ts'
import { alert, evidence } from './fixtures.ts'

test('default shared window covers alert starts with five minute padding', () => {
  const window = defaultWindow([alert, { ...alert, started_at: '2026-11-15T18:20:25Z' }])!
  assert.equal(window.window_start, '2026-11-15T18:05:25.000Z')
  assert.equal(window.window_end, '2026-11-15T18:25:25.000Z')
  assert.equal(defaultWindow([]), null)
})
test('legacy alerts with unknown starts use receipt time', () => {
  const window = defaultWindow([{ ...alert, started_at: null }])!
  assert.equal(Date.parse(window.window_start), Date.parse(alert.created_at) - 300_000)
})
test('baseline rendering derives stored telemetry without copying it', () => {
  const baselines = baselinesFromEvidence(evidence)
  assert.equal(baselines[0].service, alert.service)
  assert.equal(baselines[0].metrics.request_rate.series[0].values[1][1], '2.8')
  assert.deepEqual(baselinesFromEvidence([{ ...evidence[0], source: 'tempo' }]), [])
})
