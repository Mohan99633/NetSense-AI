import { expect, test } from '@playwright/test'

test('real dashboard, network checks, download and separate simulation', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await expect(page.getByRole('heading', {name:'Network Overview'})).toBeVisible()
  await expect(page.getByText('Live stream', {exact:true})).toBeVisible()
  await expect(page.getByText('Collecting', {exact:false})).toBeVisible()
  if (process.env.NETSENSE_SCREENSHOT) {
    await expect(page.locator('.traffic-values').first()).not.toContainText('—', {timeout:12000})
    await page.screenshot({path:process.env.NETSENSE_SCREENSHOT, fullPage:true, animations:'disabled'})
  }
  await page.getByRole('button', {name:'Run diagnostics'}).click()
  await expect(page.getByRole('checkbox', {name:/interface availability/i})).toBeChecked()
  await page.getByRole('button', {name:'Run suite'}).click()
  await expect(page.getByText('6 / 6 checks recorded')).toBeVisible()
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', {name:'JSON',exact:true}).click(),
  ])
  expect(download.suggestedFilename()).toBe('netsense-report.json')

  await page.getByRole('button', {name:'Network Simulator',exact:true}).click()
  await page.getByRole('button', {name:'Run simulation'}).click()
  await expect(page.getByRole('heading',{name:'Virtual topology'})).toBeVisible()
  await page.getByRole('button',{name:'AP 2',exact:true}).click()
  await expect(page.getByText('Initial client association · AP 2')).toBeVisible()
  await expect(page.getByRole('cell', {name:'loss percent',exact:true})).toBeVisible()

  await page.getByRole('button',{name:'Virtual Devices',exact:true}).click()
  await page.getByRole('button',{name:'Simulate devices'}).click()
  await expect(page.getByRole('cell',{name:'RECOVERING'}).first()).toBeVisible()

  await page.getByRole('button',{name:'AI Assistant',exact:true}).click()
  await page.getByRole('button',{name:'What caused the latest test failure?'}).click()
  await expect(page.getByText('NetSense Assistant · offline')).toBeVisible()
  expect(errors).toEqual([])
})

test('mobile navigation and settings persist across a reload', async ({ page }) => {
  await page.setViewportSize({width:390,height:844})
  await page.goto('/')
  await page.getByRole('button',{name:'Open navigation'}).click()
  await page.getByRole('button',{name:'Settings',exact:true}).click()
  const field=page.getByLabel('Monitoring interval (s)')
  await expect(field).toBeVisible()
  const value=(await field.inputValue())==='3'?'4':'3'
  await field.fill(value)
  await page.getByRole('button',{name:'Save settings'}).click()
  await expect(page.getByText('Settings saved.')).toBeVisible()
  await page.reload()
  await expect(field).toHaveValue(value)
  const latency = page.getByLabel('latency ms (%)')
  const loss = page.getByLabel('loss percent (%)')
  await latency.fill('19')
  await expect(page.getByRole('button',{name:'Save settings'})).toBeDisabled()
  await loss.fill('26')
  await page.getByRole('button',{name:'Save settings'}).click()
  await expect(page.getByText('Settings saved.')).toBeVisible()
  await page.reload()
  await expect(latency).toHaveValue('19')
})

test('guided comparison, host readiness and a redacted live replay', async ({ page, request }) => {
  await page.goto('/')
  await page.getByRole('button', {name:/Measurement readiness/}).click()
  await expect(page.getByText('Traffic counters', {exact:true})).toBeVisible()
  await expect(page.getByText('Verified from a live sample.').first()).toBeVisible()

  const runs = await (await request.get('/api/v1/tests/runs')).json()
  if (runs.length) {
    await expect.poll(() => Date.now() - Date.parse(runs[0].started_at)).toBeGreaterThanOrEqual(5100)
  }
  await page.getByRole('button', {name:'Troubleshoot', exact:true}).click()
  await expect(page.getByRole('heading', {name:'Guided troubleshooting', exact:true})).toBeVisible()
  await page.getByRole('button', {name:'Capture baseline', exact:true}).click()
  await expect(page.getByText('Name resolution', {exact:true})).toBeVisible()
  await page.getByRole('button', {name:'Verify after change'}).click({timeout:12000})
  await expect(page.getByRole('heading', {name:'Before and after'})).toBeVisible({timeout:12000})
  await expect(page.getByRole('cell', {name:'Inconclusive'}).first()).toBeVisible()

  await page.getByRole('button', {name:'Incident Replay', exact:true}).click()
  await page.getByRole('button', {name:'Load window'}).click()
  await expect(page.getByRole('heading', {name:'Recorded measurements'})).toBeVisible()
  await expect(page.getByRole('heading', {name:'Event timeline'})).toBeVisible()
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', {name:'Download redacted replay'}).click(),
  ])
  expect(download.suggestedFilename()).toBe('netsense-replay.json')
  await page.getByRole('combobox', {name:'Scenario', exact:true}).selectOption('ethernet')
  await page.getByRole('button', {name:'Save loaded window'}).click()
  await expect(page.getByRole('checkbox', {name:/Ethernet.*healthy/i})).toBeVisible()
})

test('model evaluation can be cancelled and restarted from the dashboard', async ({page}) => {
  await page.goto('/')
  await page.getByRole('button', {name:'AI Diagnostics', exact:true}).click()
  const evaluate = page.getByRole('button', {name:'Evaluate synthetic data'})
  await evaluate.click()
  await page.getByRole('button', {name:'Cancel operation'}).click()
  await expect(page.getByRole('alert')).toContainText('cancelled')
  await evaluate.click()
  await expect(page.getByText('confusion matrix', {exact:true})).toBeVisible({timeout:20000})
})

for (const width of [1440, 390]) {
  test(`incident summary opens and focuses the recorded evidence at ${width}px`, async ({page}) => {
    await page.setViewportSize({width, height: 850})
    await page.route(/\/api\/v1\/replay\?/, async route => {
      const query = new URL(route.request().url()).searchParams
      const start = query.get('start')!
      const end = query.get('end')!
      expect(Date.parse(end) - Date.parse(start)).toBe(15 * 60_000)
      const earlier = new Date(Date.parse(end) - 90_000).toISOString()
      const later = new Date(Date.parse(end) - 30_000).toISOString()
      await route.fulfill({json: {start, end, samples: [{
        timestamp: later, interface: 'Interface 1', connected: true,
        latency_ms: null, loss_percent: null, signal_dbm: null, download_mbps: 0.12,
      }], events: [
        {timestamp: earlier, category: 'service', type: 'service_failed', headline: 'Configured service returned an unsuccessful HTTP response', detail: {http_status: 503}},
        {timestamp: later, category: 'gap', type: 'collection_resumed', headline: 'Measurements resumed after a gap', detail: {seconds: 60}},
        {timestamp: later, category: 'link', type: 'link_up', headline: 'Link came up'},
        {timestamp: later, category: 'service', type: 'service_recovered', headline: 'Configured service recovered', detail: {http_status: 204}},
      ]}})
    })
    await page.goto('/')
    const shortcut = page.getByRole('link', {name: 'Review last 15 minutes'})
    await shortcut.focus()
    await page.keyboard.press('Enter')

    const summary = page.getByRole('region', {name: 'Incident summary'})
    await expect(summary).toContainText('1 sample · 1 gap')
    await expect(summary).toContainText('Configured service recovered')
    await expect(summary).toContainText('Link came up')
    await expect(summary).toContainText('Measurements resumed after a gap')
    const action = summary.getByRole('button', {name: 'View evidence for configured service'})
    await action.focus()
    await page.keyboard.press('Enter')
    const recovery = page.getByRole('button', {name: /Configured service recovered/})
    await expect(recovery).toBeFocused()
    await expect(recovery).toHaveAttribute('aria-pressed', 'true')
    await expect(page.getByLabel('Show events')).toHaveValue('service')
    await expect(page.getByText('Selected event at')).toBeVisible()
    await expect(page.locator('.recharts-reference-line line')).toHaveCount(1)

    await page.getByLabel('Chart metric').selectOption('signal_dbm')
    await expect(page.getByText('No wi-fi signal samples were captured in this window.')).toBeVisible()
    await summary.getByRole('button', {name: 'View evidence for network connection'}).click()
    await expect(page.getByRole('button', {name: /Link came up/})).toBeFocused()
    await expect(page.getByLabel('Show events')).toHaveValue('link')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  })
}

test('rapid range changes keep the newest replay result', async ({page}) => {
  let finishOlder!: () => void
  const holdOlder = new Promise<void>(resolve => { finishOlder = resolve })
  let olderFinished!: () => void
  const didFinishOlder = new Promise<void>(resolve => { olderFinished = resolve })

  await page.route(/\/api\/v1\/replay\?/, async route => {
    const query = new URL(route.request().url()).searchParams
    const start = query.get('start')!
    const end = query.get('end')!
    const minutes = (Date.parse(end) - Date.parse(start)) / 60_000
    if (minutes === 30) {
      await holdOlder
      await route.fulfill({json: {start, end, samples: [], events: [
        {timestamp: end, category: 'link', type: 'link_down', headline: 'Link went down'},
      ]}}).catch(() => undefined)
      olderFinished()
    } else {
      expect(minutes).toBe(60)
      await route.fulfill({json: {start, end, samples: [], events: []}})
    }
  })

  try {
    await page.goto('/#incident-replay')
    const oldRequest = page.waitForRequest(url => url.url().includes('/api/v1/replay?'))
    await page.getByRole('button', {name: 'Last 30 minutes'}).click()
    await oldRequest
    await page.getByRole('button', {name: 'Last 60 minutes'}).click()
    const summary = page.getByRole('region', {name: 'Incident summary'})
    await expect(summary.getByText('No change recorded in this window.')).toHaveCount(3)
    finishOlder()
    await didFinishOlder
    await expect(summary).toContainText('0 samples · 0 gaps')
    await expect(summary).not.toContainText('Link went down')
    await expect(page.getByRole('button', {name: 'Last 60 minutes'})).toHaveAttribute('aria-pressed', 'true')
  } finally {
    finishOlder()
  }
})
