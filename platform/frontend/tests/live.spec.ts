import { expect, test } from '@playwright/test'
import type { Incident } from '../src/api/types'

// Explicit opt-in only: this invokes the real AI investigator once and may incur model usage.
test('live API: browse incidents and complete one investigation', async ({
  page,
  request,
}, testInfo) => {
  test.setTimeout(300_000)
  const response = await request.get('/api/incidents')
  expect(response.ok()).toBe(true)
  const incidents = (await response.json()) as Incident[]
  expect(incidents.length).toBeGreaterThan(0)
  const latest = [...incidents].sort(
    (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at),
  )[0]
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/incidents')
  await expect(page.locator('.incident-row')).toHaveCount(Math.min(incidents.length, 50))
  await page.screenshot({ path: testInfo.outputPath('live-dashboard.png'), fullPage: true })
  await page.locator(`.incident-row[href="/incidents/${latest.id}"]`).click()
  await expect(
    page.getByRole('heading', { name: latest.title, exact: true, level: 1 }),
  ).toBeVisible()
  const completed = page.waitForResponse(
    (res) =>
      res.url().endsWith(`/incidents/${latest.id}/investigate`) &&
      res.request().method() === 'POST',
    { timeout: 280_000 },
  )
  await page.getByRole('button', { name: 'Investigate', exact: true }).click()
  await expect(page.getByText('Investigating this incident', { exact: true })).toBeVisible()
  const result = await completed
  expect(result.status()).toBe(200)
  await expect(
    page.getByRole('heading', { name: 'Investigation complete', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.markdown')).not.toBeEmpty()
  await page.screenshot({ path: testInfo.outputPath('live-investigation.png'), fullPage: true })
  await page.getByRole('tab', { name: 'Metric evidence' }).click()
  await expect(page.getByRole('heading', { name: 'Historical metric evidence' })).toBeVisible()
  expect(errors).toEqual([])
})
