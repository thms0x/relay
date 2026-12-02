import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { alert, alerts, evidence, investigation, investigationDetail, now, run } from './fixtures'
import type { RunSummary } from '../src/api/types'

async function mockApi(page: Page) {
  await page.clock.setFixedTime(now)
  await page.route('**/api/alerts', (route) => route.fulfill({ json: alerts }))
  await page.route(`**/api/alerts/${alert.id}`, (route) => route.fulfill({ json: alert }))
  await page.route(`**/api/alerts/${alert.id}/events`, (route) =>
    route.fulfill({
      json: [
        {
          id: 'event',
          alert_id: alert.id,
          status: 'firing',
          outcome: 'opened',
          received_at: alert.first_received_at,
        },
      ],
    }),
  )
  await page.route('**/api/investigations', (route) => route.fulfill({ json: [investigation] }))
  await page.route('**/api/investigations?alert_id=*', (route) =>
    route.fulfill({ json: [investigation] }),
  )
  await page.route(`**/api/investigations/${investigation.id}`, (route) =>
    route.fulfill({ json: investigationDetail }),
  )
  await page.route(`**/api/investigations/${investigation.id}/runs`, (route) =>
    route.fulfill({ json: [run] }),
  )
  await page.route(`**/api/investigations/${investigation.id}/runs/${run.id}`, (route) =>
    route.fulfill({ json: run }),
  )
  await page.route(`**/api/investigations/${investigation.id}/runs/${run.id}/evidence`, (route) =>
    route.fulfill({ json: evidence }),
  )
}
test.beforeEach(async ({ page }) => {
  await mockApi(page)
})

test('Relay branding and page titles follow navigation', async ({ page }) => {
  await page.goto('/investigations')
  const brand = page.getByRole('link', { name: 'Relay home' })
  await expect(brand).toBeVisible()
  await expect(brand).toHaveText('Relay')
  await expect(brand.locator('img')).toHaveAttribute('src', '/favicon.svg')
  await expect(page).toHaveTitle('Investigations · Relay')
  await page.getByRole('navigation', { name: 'Main navigation' }).getByText('Alerts').click()
  await expect(page).toHaveTitle('Alerts · Relay')
  await brand.click()
  await expect(page).toHaveTitle('Investigations · Relay')
  await page.getByRole('link', { name: 'New manual investigation', exact: true }).click()
  await expect(page).toHaveTitle('New manual investigation · Relay')
  await expect(page.locator('.app-footer')).toContainText('Relay')
})

test('alerts dashboard filters and restores navigation, and old links redirect', async ({
  page,
}, testInfo) => {
  await page.goto('/incidents')
  await expect(page).toHaveURL(/\/alerts$/)
  await expect(page.getByRole('heading', { name: 'Alerts', exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Total alerts: 6' })).toBeVisible()
  await expect(page.locator('.alert-row')).toHaveCount(6)
  await page.getByRole('combobox', { name: 'Status', exact: true }).selectOption('firing')
  await expect(page.locator('.alert-row')).toHaveCount(2)
  await page.getByRole('textbox', { name: 'Search alerts' }).fill('higherror')
  await expect(page.locator('.alert-row')).toHaveCount(1)
  await page.locator('.alert-row').click()
  await expect(page.getByRole('heading', { name: 'HighErrorRate', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Delivery history' })).toBeVisible()
  await page
    .getByRole('navigation', { name: 'Breadcrumb' })
    .getByRole('link', { name: 'Alerts' })
    .click()
  await expect(page.getByRole('textbox', { name: 'Search alerts' })).toHaveValue('higherror')
  await page.goto(`/incidents/${alert.id}`)
  await expect(page).toHaveURL(new RegExp(`/alerts/${alert.id}$`))
  await page.screenshot({ path: testInfo.outputPath('alert.png'), fullPage: true })
})

test('new alerts and linked investigation status appear without a manual refresh', async ({
  page,
}) => {
  let visibleAlerts: typeof alerts = []
  await page.route('**/api/alerts', (route) => route.fulfill({ json: visibleAlerts }))
  await page.goto('/alerts')
  await expect(page.getByText('A clear place to start')).toBeVisible()
  visibleAlerts = alerts
  await expect(page.locator('.alert-row')).toHaveCount(alerts.length)

  let status: RunSummary['status'] = 'queued'
  await page.route('**/api/investigations?alert_id=*', (route) =>
    route.fulfill({ json: [{ ...investigation, latest_run: { ...run, status } }] }),
  )
  await page.goto(`/alerts/${alert.id}`)
  const linked = page.getByRole('link', { name: /Checkout investigation/ })
  await expect(linked).toContainText('Queued')
  await expect(page.getByRole('link', { name: 'Start manual investigation' })).toBeVisible()
  status = 'completed'
  await expect(linked).toContainText('Completed')
  await linked.click()
  await expect(page.getByRole('heading', { name: 'Findings', exact: true })).toBeVisible()
})

test('selects reusable alerts, confirms UTC window, and submits one queued case', async ({
  page,
}, testInfo) => {
  let calls = 0
  await page.route('**/api/investigations', async (route) => {
    if (route.request().method() !== 'POST') return route.fulfill({ json: [investigation] })
    calls++
    const payload = route.request().postDataJSON()
    expect(payload.alert_ids).toEqual([alert.id, alerts[1].id].sort())
    expect(payload.title).toBe('Checkout investigation')
    expect(payload.window_start).toMatch(/Z$/)
    expect(route.request().headers()['idempotency-key']).toMatch(/^[0-9a-f-]{36}$/)
    expect(route.request().headers()['content-type']).toBe('application/json')
    await route.fulfill({ status: 202, json: investigationDetail })
  })
  await page.goto(`/investigations/new?alert=${alert.id}`)
  await expect(page.getByRole('checkbox', { name: /HighErrorRate/ })).toBeChecked()
  await page.getByRole('checkbox', { name: /ServiceUnavailable/ }).check()
  await page.getByLabel('Title (optional)').fill('Checkout investigation')
  await expect(page.getByLabel('Window start (UTC)')).not.toHaveValue('')
  await page.screenshot({ path: testInfo.outputPath('new-case.png'), fullPage: true })
  await page.getByRole('button', { name: 'Start investigation', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/investigations/${investigation.id}$`))
  expect(calls).toBe(1)
  await expect(page.getByRole('heading', { name: 'Linked alerts' })).toBeVisible()
})

test('reports and all evidence remain available after reload', async ({ page }, testInfo) => {
  await page.goto(`/investigations/${investigation.id}`)
  await expect(page.getByRole('heading', { name: 'Findings', exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Findings', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Historical metric evidence' })).toBeVisible()
  await page.getByText('2 samples · Series 1').click()
  await expect(page.getByRole('cell', { name: '2.8', exact: true })).toBeVisible()
  await page.locator('.evidence-step summary').click()
  await expect(page.locator('.evidence-step')).toContainText('http_requests_total')
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download' }).click()
  expect((await download).suggestedFilename()).toBe(`relay-${run.id}.md`)
  await page.screenshot({ path: testInfo.outputPath('saved-case.png'), fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  const accessibility = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
    .analyze()
  expect(accessibility.violations).toEqual([])
})

test('polls background progress across reloads without submitting more work', async ({ page }) => {
  let status: RunSummary['status'] = 'queued'
  await page.route(`**/api/investigations/${investigation.id}/runs`, (route) =>
    route.fulfill({ json: [{ ...run, status, analysis: undefined }] }),
  )
  await page.route(`**/api/investigations/${investigation.id}/runs/${run.id}`, (route) =>
    route.fulfill({
      json: { ...run, status, analysis: status === 'completed' ? run.analysis : null },
    }),
  )
  await page.goto(`/investigations/${investigation.id}`)
  await expect(page.getByRole('heading', { name: 'Investigation queued' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run again' })).toBeDisabled()
  status = 'running'
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Investigation running' })).toBeVisible()
  await expect(page.getByText(/You can leave this page or close the browser/)).toBeVisible()
  status = 'completed'
  await expect(page.getByRole('heading', { name: 'Findings', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Run again' })).toBeEnabled()
})

test('reruns preserve earlier reports and failed partial evidence', async ({ page }) => {
  const second = {
    ...run,
    id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    number: 2,
    status: 'failed',
    analysis: null,
    error: { type: 'TelemetryError', message: 'Telemetry unavailable.' },
  }
  let started = false
  await page.route(`**/api/investigations/${investigation.id}/runs`, async (route) => {
    if (route.request().method() === 'POST') {
      started = true
      return route.fulfill({ status: 202, json: second })
    }
    return route.fulfill({ json: started ? [second, run] : [run] })
  })
  await page.route(`**/api/investigations/${investigation.id}/runs/${second.id}`, (route) =>
    route.fulfill({ json: second }),
  )
  await page.route(
    `**/api/investigations/${investigation.id}/runs/${second.id}/evidence`,
    (route) => route.fulfill({ json: evidence.map((item) => ({ ...item, run_id: second.id })) }),
  )
  await page.goto(`/investigations/${investigation.id}`)
  await page.getByRole('button', { name: 'Run again' }).click()
  await expect(page.getByText(/Telemetry unavailable/)).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Historical metric evidence' })).toBeVisible()
  await page.getByLabel('Selected run').selectOption(run.id)
  await expect(page.getByRole('heading', { name: 'Findings', exact: true })).toBeVisible()
})

test('creation validates windows and retries network failures with the same key', async ({
  page,
}) => {
  const keys: string[] = []
  await page.route('**/api/investigations', async (route) => {
    keys.push(route.request().headers()['idempotency-key'])
    if (keys.length === 1) return route.abort('failed')
    return route.fulfill({ status: 202, json: investigationDetail })
  })
  await page.goto(`/investigations/new?alert=${alert.id}`)
  await page.getByLabel('Window end (UTC)').fill('2026-11-18T10:00:00')
  await expect(page.getByRole('button', { name: 'Start investigation' })).toBeDisabled()
  await expect(page.getByRole('alert')).toContainText('at most 24 hours')
  await page.getByRole('button', { name: 'Use alert time window' }).click()
  await page.getByRole('button', { name: 'Start investigation' }).click()
  await expect(page.getByRole('alert')).toContainText('couldn’t reach')
  await page.getByRole('button', { name: 'Start investigation' }).click()
  await expect(page).toHaveURL(new RegExp(`/investigations/${investigation.id}$`))
  expect(keys.length).toBe(2)
  expect(keys[0]).toBe(keys[1])
})

test('empty, error, missing resources, and case list are useful', async ({ page }) => {
  await page.goto('/investigations')
  await expect(page.getByRole('link', { name: /Checkout investigation/ })).toBeVisible()
  await page.route('**/api/alerts', (route) => route.fulfill({ json: [] }))
  await page.goto('/alerts')
  await expect(page.getByText('A clear place to start')).toBeVisible()
  await page.route(`**/api/alerts/${alert.id}`, (route) =>
    route.fulfill({ status: 404, json: { detail: 'Not found' } }),
  )
  await page.goto(`/alerts/${alert.id}`)
  await expect(page.getByRole('alert')).toContainText('could not be found')
  await page.route('**/api/investigations', (route) => route.fulfill({ status: 503, json: {} }))
  await page.goto('/investigations')
  await expect(page.getByRole('alert')).toContainText('503')
})
