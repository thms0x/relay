import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { incident, incidents, investigation, now } from './fixtures'

async function mockApi(page: Page) {
  await page.clock.setFixedTime(now)
  await page.route('**/api/incidents', (route) => route.fulfill({ json: incidents }))
  await page.route(`**/api/incidents/${incident.id}`, (route) => route.fulfill({ json: incident }))
}
test.beforeEach(async ({ page }) => {
  await mockApi(page)
})

test('dashboard aggregates real responses, filters, and restores the filtered view', async ({
  page,
}, testInfo) => {
  await page.goto('/incidents')
  await expect(page.getByRole('heading', { name: 'Investigations', exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Total incidents: 6' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Open: 2' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Resolved: 4' })).toBeVisible()
  await expect(page.locator('.incident-row')).toHaveCount(6)
  await expect(page.getByRole('figure')).toHaveAccessibleName(/6 incidents/)
  await page.screenshot({ path: testInfo.outputPath('dashboard.png'), fullPage: true })
  const accessibility = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
    .analyze()
  expect(accessibility.violations).toEqual([])
  await page.getByRole('combobox', { name: 'Status', exact: true }).selectOption('open')
  await expect(page.locator('.incident-row')).toHaveCount(2)
  await page.getByRole('combobox', { name: 'Severity' }).selectOption('critical')
  await page.getByRole('combobox', { name: 'Service', exact: true }).selectOption('orders-api')
  await page.getByRole('combobox', { name: 'Time period' }).selectOption('1')
  await page.getByRole('textbox', { name: 'Search incidents' }).fill('higherror')
  await expect(page.locator('.incident-row')).toHaveCount(1)
  await page.locator('.incident-row').click()
  await expect(page.getByRole('heading', { name: 'HighErrorRate', exact: true })).toBeVisible()
  await page
    .getByRole('navigation', { name: 'Breadcrumb' })
    .getByRole('link', { name: 'Investigations' })
    .click()
  await expect(page.getByRole('textbox', { name: 'Search incidents' })).toHaveValue('higherror')
  await expect(page.locator('.incident-row')).toHaveCount(1)
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect(page.locator('.incident-row')).toHaveCount(6)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
})

test('investigation remains pending across navigation, prevents duplicate submits, and renders evidence', async ({
  page,
}, testInfo) => {
  let calls = 0
  let finish: () => void = () => {}
  const completion = new Promise<void>((resolve) => {
    finish = resolve
  })
  await page.route(`**/api/incidents/${incident.id}/investigate`, async (route) => {
    calls++
    await completion
    await route.fulfill({ json: investigation })
  })
  await page.goto(`/incidents/${incident.id}`)
  await expect(page.getByText('Let’s investigate.')).toBeVisible()
  await page.getByRole('button', { name: 'Investigate', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Investigating…' })).toBeDisabled()
  await expect(page.getByText('Investigating this incident', { exact: true })).toBeVisible()
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('link').click()
  await page.locator('.active-investigations').getByRole('link', { name: 'View' }).click()
  await expect(page.getByRole('button', { name: 'Investigating…' })).toBeDisabled()
  expect(calls).toBe(1)
  finish()
  await expect(page.getByText('Investigation complete', { exact: true })).toBeVisible()
  await expect(
    page.getByRole('heading', { name: 'Remaining uncertainties', exact: true }),
  ).toBeVisible()
  await expect(page.getByRole('cell', { name: '0.7 errors/s' })).toBeVisible()
  await expect(page.locator('.markdown pre')).toContainText('http_requests_total')
  // Running analysis does not resolve the incident.
  await expect(page.locator('.detail-metadata').getByText('Open', { exact: true })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('investigation.png'), fullPage: true })
  const accessibility = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
    .analyze()
  expect(accessibility.violations).toEqual([])
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download' }).click()
  expect((await download).suggestedFilename()).toBe(`sentinelops-${incident.id}.md`)
  await page.getByRole('tab', { name: 'Alert details' }).click()
  await expect(page.getByRole('heading', { name: 'Original alert' })).toBeVisible()
  await expect(page.locator('.metadata-list').first()).toContainText('18:10:25 UTC')
  await expect(page.locator('.metadata-list').first()).toContainText('18:10:31 UTC')
  await expect(page.getByRole('heading', { name: 'Labels', exact: true })).toBeVisible()
  await page.getByRole('tab', { name: 'Metric evidence' }).click()
  await expect(page.getByText('Historical metric evidence')).toBeVisible()
  await page.getByText('2 samples · Series 1').click()
  await expect(page.getByRole('cell', { name: '2.8', exact: true })).toBeVisible()
  await expect(page.getByText(/This query returned no samples/)).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
})

test('loading, empty, filtered-empty, server error, and missing incident states are useful', async ({
  page,
}) => {
  let finish: () => void = () => {}
  const completion = new Promise<void>((resolve) => {
    finish = resolve
  })
  await page.route('**/api/incidents', async (route) => {
    await completion
    await route.fulfill({ json: [] })
  })
  await page.goto('/incidents')
  await expect(page.getByText('Loading incidents…')).toBeVisible()
  finish()
  await expect(page.getByText('A clear place to start')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Total incidents: 0' })).toBeVisible()
  await page.route('**/api/incidents', (route) =>
    route.fulfill({ status: 500, json: { detail: 'Internal server error' } }),
  )
  await page.getByRole('button', { name: 'Refresh' }).click()
  await expect(page.getByRole('alert')).toContainText('HTTP 500')
  await page.route('**/api/incidents', (route) => route.fulfill({ json: incidents }))
  await page.getByRole('button', { name: 'Try again' }).click()
  await page.getByRole('textbox', { name: 'Search incidents' }).fill('no-match-for-this-query')
  await expect(page.getByText('No incidents match your filters')).toBeVisible()
  await page.route(`**/api/incidents/${incident.id}`, (route) =>
    route.fulfill({ status: 404, json: { detail: 'Incident not found' } }),
  )
  await page.goto(`/incidents/${incident.id}`)
  await expect(page.getByRole('alert')).toContainText('This incident could not be found.')
})

test('failed investigations can be retried and retain the prior report', async ({ page }) => {
  let calls = 0
  await page.route(`**/api/incidents/${incident.id}/investigate`, (route) => {
    calls++
    return calls === 2
      ? route.fulfill({ status: 500, json: { detail: 'Failure' } })
      : route.fulfill({ json: investigation })
  })
  await page.goto(`/incidents/${incident.id}`)
  await page.getByRole('button', { name: 'Investigate', exact: true }).click()
  await expect(page.getByText('Investigation complete', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Investigate again' }).click()
  await expect(page.getByRole('alert')).toContainText('HTTP 500')
  await expect(page.getByRole('heading', { name: 'Previous report' })).toBeVisible()
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('Investigation complete', { exact: true })).toBeVisible()
  expect(calls).toBe(3)
})

test('untrusted Markdown cannot execute HTML, javascript links, or remote images', async ({
  page,
}) => {
  const unsafe = {
    ...investigation,
    analysis:
      '## Incident summary\n<script>window.compromised=true</script>\n\n<img src="x" onerror="window.compromised=true">\n\n[click](javascript:alert(1))\n\n![external](https://example.com/tracking.png)\n\n## Remaining uncertainties\nUnknown.',
  }
  await page.route(`**/api/incidents/${incident.id}/investigate`, (route) =>
    route.fulfill({ json: unsafe }),
  )
  await page.goto(`/incidents/${incident.id}`)
  await page.getByRole('button', { name: 'Investigate', exact: true }).click()
  await expect(page.getByText('Investigation complete', { exact: true })).toBeVisible()
  await expect(
    page.locator(
      '.markdown script, .markdown img, .markdown [onerror], .markdown a[href^="javascript:"]',
    ),
  ).toHaveCount(0)
  await expect(page.locator('.markdown')).toContainText('[Image omitted: external]')
})

test('missing alert metadata, unknown values, keyboard tabs, and invalid API content', async ({
  page,
}) => {
  await page.route(`**/api/incidents/${incident.id}`, (route) =>
    route.fulfill({
      json: {
        ...incident,
        status: 'acknowledged',
        severity: 'custom',
        alert_started_at: null,
        alert_labels: null,
        alert_annotations: null,
      },
    }),
  )
  await page.goto(`/incidents/${incident.id}`)
  await expect(page.locator('.detail-metadata')).toContainText('Acknowledged')
  await expect(page.locator('.detail-metadata')).toContainText('Not provided')
  await page.getByRole('tab', { name: 'Investigation', exact: true }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Alert details' })).toBeFocused()
  await expect(page.getByText('No labels were provided with this alert.')).toBeVisible()
  await page.keyboard.press('End')
  await expect(page.getByRole('tab', { name: 'Metric evidence' })).toBeFocused()
  await expect(page.getByText('Evidence starts with an investigation')).toBeVisible()
  await page.route('**/api/incidents', (route) =>
    route.fulfill({ contentType: 'text/html', body: '<html>wrong proxy</html>' }),
  )
  await page.goto('/incidents')
  await expect(page.getByRole('alert')).toContainText('unexpected response')
})
