import { expect, test } from '@playwright/test'
import type { Alert, InvestigationDetail, RunSummary } from '../src/api/types'

// Explicit opt-in: queues one real agent run and may incur model usage.
test('live API: create a case and reload its persisted report', async ({ page, request }) => {
  test.setTimeout(300_000)
  const response = await request.get('/api/alerts')
  expect(response.ok()).toBe(true)
  const alerts = (await response.json()) as Alert[]
  expect(alerts.length).toBeGreaterThan(0)
  const alert = alerts[0]
  const anchor = Date.parse(alert.started_at || alert.created_at)
  const created = await request.post('/api/investigations', {
    headers: { 'Idempotency-Key': crypto.randomUUID() },
    data: {
      alert_ids: [alert.id],
      window_start: new Date(anchor - 300_000).toISOString(),
      window_end: new Date(anchor + 300_000).toISOString(),
    },
  })
  expect(created.status()).toBe(202)
  const investigation = (await created.json()) as InvestigationDetail
  await expect
    .poll(
      async () => {
        const result = await request.get(`/api/investigations/${investigation.id}/runs`)
        return ((await result.json()) as RunSummary[])[0].status
      },
      { timeout: 280_000, intervals: [2000] },
    )
    .toBe('completed')
  await page.goto(`/investigations/${investigation.id}`)
  await expect(page.locator('.markdown')).not.toBeEmpty()
  await page.reload()
  await expect(page.locator('.markdown')).not.toBeEmpty()
})
