// Issue #730: the on-screen keyboard must not cover the field being typed in. Playwright cannot raise a real iOS
// keyboard, so the spec stubs `window.visualViewport` (as iOS Safari reports it: the layout viewport keeps its height,
// the visual viewport shrinks) and fires `resize`. Real-device checking stays with the person.
import { expect, test, type Locator, type Page } from '@playwright/test'
import { api, rp } from './helpers'

const KEYBOARD = 300

declare global {
  interface Window { __keyboard: (px: number) => void }
}

async function fakeVisualViewport(page: Page) {
  await page.addInitScript(() => {
    let kb = 0
    const vv = new EventTarget() as EventTarget & Record<string, number>
    Object.defineProperties(vv, {
      height: { get: () => window.innerHeight - kb },
      width: { get: () => window.innerWidth },
      offsetTop: { value: 0 }, offsetLeft: { value: 0 }, pageTop: { value: 0 }, pageLeft: { value: 0 }, scale: { value: 1 },
    })
    Object.defineProperty(window, 'visualViewport', { value: vv, configurable: true })
    window.__keyboard = (px) => { kb = px; vv.dispatchEvent(new Event('resize')) }
  })
}

const openKeyboard = (page: Page) => page.evaluate((px) => window.__keyboard(px), KEYBOARD)

/** the box lies fully inside the visual viewport (the part of the screen the keyboard leaves) */
async function expectAboveKeyboard(page: Page, target: Locator) {
  await expect.poll(async () => {
    const box = await target.boundingBox()
    const vvh = await page.evaluate(() => window.visualViewport!.height)
    if (!box) return 'no box'
    return box.y >= 0 && box.y + box.height <= vvh + 1 ? 'visible' : `y=${box.y} h=${box.height} vv=${vvh}`
  }).toBe('visible')
}

const view = {
  configured: true, problems: [], settings_link: '', sandbox_configured: true, sandboxes: [], default_sandbox: '', deploys_paused: false, base: 'main', in_prod_sha: null,
  last_deployed: null, deployments: [], job: null, locked: false,
  commits: [3, 2].map((n) => ({ sha: `${n}`.repeat(40), subject: `Change ${n}`, at: '2026-01-01T00:00:00+00:00', ticket: n, pr: 100 + n, in_prod: false, verified: false })),
}
const SHA3 = '3'.repeat(40)

test.describe('the on-screen keyboard (mobile)', () => {
  test.skip(({ isMobile }) => !isMobile, 'mobile only')
  test.beforeEach(async ({ page }) => { await fakeVisualViewport(page) })

  test('the typed-yes sheet stays above the keyboard', async ({ page }) => {
    await page.route(/\/api\/repos\/alpha\/deploy(\?.*)?$/, (r) => r.fulfill({ json: view }))
    await page.route(/\/api\/repos\/alpha\/deploy\/release\//, (r) => r.fulfill({
      json: {
        commit: view.commits[0], commits: view.commits,
        tickets: [{ number: 3, title: 'Ticket 3', sha: '', umbrella: false, parent: null, toggle_names: [] }],
        toggles: [], toggles_available: true, warnings: [], verified: false, last_deployed: null,
        summary: { features: ['Add invoices'], fixes: [] }, risks: [], overall_risk: 'low',
      },
    }))
    await page.goto(rp(`/deploy/${SHA3}`))
    await page.getByTestId('deploy-go').click()
    const sheet = page.getByTestId('deploy-sure')
    await expect(sheet).toBeVisible()
    await openKeyboard(page)
    await page.getByTestId('deploy-sure-input').focus()
    await expectAboveKeyboard(page, page.getByTestId('deploy-sure-input'))
    await expectAboveKeyboard(page, page.getByTestId('deploy-confirm'))
  })

  test('the Daily live composer stays above the keyboard and the tab bar', async ({ page }) => {
    // the fake daily ends at once, so serve a running one (and no event stream: the page just reads it)
    await page.route(/\/api\/repos\/alpha\/dailies\/7$/, (r) => r.fulfill({
      json: {
        id: 7, started_at: '2026-12-11T09:00:00Z', ended_at: null, duration_s: null, status: 'running', ended_by: null, started_by: 'Kay', participants: 0, items: 0,
        since: null, until: null, window_capped: false, recap: null, summary: '', error: null, cost_usd: 0, participant_list: [], entries: [], item_list: [], users: [],
        state: { status: 'running', speaking: null, waiting_for: [], present: 1 },
      },
    }))
    await page.route(/\/api\/repos\/alpha\/dailies\/7\/(join|events)/, (r) => r.abort())
    await page.goto(rp('/daily/7'))
    const composer = page.getByTestId('daily-composer')
    await expect(composer).toBeVisible()
    // no keyboard: the composer sits above the tab bar
    const bar = (await page.getByTestId('mobile-tab-bar').boundingBox())!
    const box = (await composer.boundingBox())!
    expect(box.y + box.height).toBeLessThanOrEqual(bar.y + 1)
    await openKeyboard(page)
    await composer.focus()
    await expectAboveKeyboard(page, composer)
  })

  test('a long drawer scrolls inside and stays above the keyboard', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 640 })
    // many candidates, so the Import drawer is taller than the screen
    const candidates = Array.from({ length: 12 }, (_, i) => ({ path: `/skills/s${i}`, name: `skill-${i}`, description: 'A skill', already_imported: null, origin: 'user' }))
    await page.route(/\/api\/skills\/import\/preview$/, (r) => r.fulfill({ json: { candidates, ref: null, sha: null, notes: [] } }))
    await page.goto('/skills')
    // the empty state repeats the Import button; the header one is first
    await page.getByTestId('skills-import').first().click()
    const dialog = page.getByTestId('import-dialog')
    await expect(dialog).toBeVisible()
    await page.getByLabel('GitHub URL').fill('https://github.com/o/r')
    await page.getByRole('button', { name: 'List skills' }).click()
    await expect(page.getByTestId('import-candidates')).toBeVisible()
    await openKeyboard(page)
    const input = page.getByLabel('GitHub URL')
    await input.focus()
    // the drawer's own scroller (the dialog's parent) scrolls, and the drawer's bottom edge is above the keyboard
    const scroller = dialog.locator('xpath=..')
    expect(await scroller.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true)
    await expectAboveKeyboard(page, input)
    const last = page.getByLabel('skill-11')
    await last.scrollIntoViewIfNeeded()
    await expectAboveKeyboard(page, last)
    const drawer = page.getByRole('dialog')
    await expect.poll(async () => {
      const box = await drawer.boundingBox()
      const vvh = await page.evaluate(() => window.visualViewport!.height)
      return !!box && box.y + box.height <= vvh + 1
    }).toBe(true)
  })

  test('a chat composer stays above the keyboard', async ({ page }) => {
    // the chat panel is behind a feature toggle: serve it on
    await page.route(/\/api\/features$/, (r) => r.fulfill({
      json: { new: [], toggles: [{ name: 'mifal-157-followups-chat', state: 'on' }, { name: 'mifal-156-followups-grouped', state: 'off' }] },
    }))
    await page.goto(rp('/follow-ups'))
    await page.getByTestId('followups-chat-open').click()
    const input = page.getByTestId('chat-input')
    await expect(input).toBeVisible()
    await openKeyboard(page)
    await input.focus()
    await expectAboveKeyboard(page, input)
    await expectAboveKeyboard(page, page.getByTestId('chat-send'))
  })
})
