// The Brain Map's layout (#938, design 867): the canvas fills the window under one toolbar, and on a phone under the
// design's top bar and the row of health chips, above the tab bar. The map API answers from a stub.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const DESKTOP = { width: 1280, height: 800 }
const PHONE = { width: 360, height: 780 }
const THEMES = ['light', 'dark'] as const
const REPO = 'acme/app'
const FOLDERS = [['gotcha', 'gotchas'], ['convention', 'conventions'], ['decision', 'decisions'], ['how-to-run', 'how-to-run'], ['topic', 'topics']] as const

const note = (id: string, cluster: string, title: string, i: number) => ({
  id, path: `${id}.md`, title, type: cluster, kind: '', cluster, is_hub: cluster === 'hub', is_topic: cluster === 'topic', repos: [REPO], sources: [], verified: '2026-11-20',
  updated: '2026-11-20', team: false, summary: '', backlinks: 0, stale: i % 7 === 3, shown: 5, inlined: 0, opened: i % 3 ? 3 : 0, cited: 0, last_used: '2026-12-01T10:00:00Z',
  paths: [], pending: i % 9 === 4, health: i % 7 === 3 ? ['stale'] : i % 9 === 4 ? ['pending'] : [],
})
function fixture(count: number) {
  const hub = note(`repos/${REPO}/_hub`, 'hub', 'Hub', 0)
  const notes = [hub]
  const links: { src: string; dst: string; broken: boolean }[] = []
  for (let i = 0; i < count; i++) {
    const [cluster, folder] = FOLDERS[i % FOLDERS.length]
    const id = cluster === 'topic' ? `topics/t${i}` : `repos/${REPO}/${folder}/n${i}`
    notes.push(note(id, cluster, `Note ${i}`, i + 1))
    links.push({ src: hub.id, dst: id, broken: false })
  }
  return { repo: REPO, notes, links, together: [], positions: {} }
}
async function stubMap(page: Page) {
  await page.route('**/brain/map', (route) => route.fulfill({ json: fixture(15) }))
}
const open = async (page: Page, size: { width: number; height: number }) => {
  await page.setViewportSize(size)
  await stubMap(page)
  await page.goto(rp('/knowledge?view=map'))
  await expect(page.getByTestId('map-bubble').first()).toBeVisible()
  // the e2e server runs with the owner key off: its banner comes with its own request and moves the page
  await expect(page.getByTestId('owner-off-banner')).toBeVisible()
}
const box = async (page: Page, testId: string) => (await page.getByTestId(testId).boundingBox())!
const canvas = async (page: Page) => (await page.locator('.react-flow').boundingBox())!

async function shoot(page: Page, size: { width: number; height: number }, name: string) {
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme })
    await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
    await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
    const file = `map-one-repo--full-screen/${name}-${theme}.png`
    fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
    await page.screenshot({ path: path.join(SHOTS, file) })
  }
}

test.describe('brain map layout', () => {
  test.skip(({ isMobile }) => isMobile, 'it sets its own sizes')

  test('desktop: the map ends at the bottom of the window and the page does not scroll', async ({ page }) => {
    await open(page, DESKTOP)
    const c = await canvas(page)
    expect(Math.abs(c.y + c.height - DESKTOP.height)).toBeLessThanOrEqual(1)
    expect(await page.evaluate(() => document.scrollingElement!.scrollHeight <= window.innerHeight)).toBe(true)
    // one toolbar row: the switch, search, filters, edges and Whole brain share it
    const bar = await box(page, 'map-toolbar')
    for (const id of ['knowledge-view', 'map-search', 'map-filters', 'map-edges', 'map-whole']) {
      const b = await box(page, id)
      expect(b.y).toBeGreaterThanOrEqual(bar.y - 1)
      expect(b.y + b.height).toBeLessThanOrEqual(bar.y + bar.height + 1)
    }
    // the health chips and the crumb float over the map
    const strip = await box(page, 'health-strip')
    expect(strip.y).toBeGreaterThanOrEqual(c.y)
    expect(strip.y + strip.height).toBeLessThan(c.y + c.height / 2)
    await shoot(page, DESKTOP, 'desktop')
  })

  test('tablet width: the toolbar stays on one row with room for the search and Whole brain', async ({ page }) => {
    const size = { width: 800, height: 800 }
    await open(page, size)
    const bar = await box(page, 'map-toolbar')
    const search = await box(page, 'map-search')
    const whole = await box(page, 'map-whole')
    expect(search.width).toBeGreaterThanOrEqual(150)
    expect(whole.x + whole.width).toBeLessThanOrEqual(size.width)
    expect(whole.y + whole.height).toBeLessThanOrEqual(bar.y + bar.height + 1)
    await expect(page.getByTestId('map-edges-menu')).toBeVisible()
  })

  test('phone: the top bar, the chips and the whole map are above the tab bar', async ({ page }) => {
    await open(page, PHONE)
    const tabs = await box(page, 'mobile-tab-bar')
    const top = await box(page, 'map-topbar')
    const strip = await box(page, 'health-strip')
    const c = await canvas(page)
    await expect(page.getByTestId('map-topbar-repo')).toHaveText(REPO)
    await expect(page.getByTestId('map-title')).toContainText('Knowledge · Map')
    expect(strip.y).toBeGreaterThanOrEqual(top.y + top.height - 1)
    expect(c.y).toBeGreaterThanOrEqual(strip.y + strip.height - 1)
    expect(c.y + c.height).toBeLessThanOrEqual(tabs.y + 1)
    expect(tabs.y + tabs.height).toBeLessThanOrEqual(PHONE.height + 1)
    expect(await page.evaluate(() => document.scrollingElement!.scrollHeight <= window.innerHeight)).toBe(true)
    for (const id of ['map-back-notes', 'map-search-open', 'map-filters', 'map-edges-menu']) await expect(page.getByTestId(id)).toBeVisible()
    await shoot(page, PHONE, '360')
    await page.getByTestId('map-search-open').click()
    await expect(page.getByTestId('map-search')).toBeFocused()
  })

  test('the Legend button opens and closes the legend: mouse, touch and keyboard', async ({ browser }) => {
    const ctx = await browser.newContext({ viewport: DESKTOP, hasTouch: true })
    const page = await ctx.newPage()
    await open(page, DESKTOP)
    const button = page.getByTestId('map-legend-button')
    const legend = page.getByTestId('map-legend')
    const b = await button.boundingBox()
    const c = await canvas(page)
    expect(b!.x).toBeLessThan(c.x + c.width / 2) // bottom left
    expect(b!.y).toBeGreaterThan(c.y + c.height / 2)
    await expect(legend).toHaveCount(0)
    await button.click()
    await expect(legend).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(legend).toHaveCount(0)
    await button.tap()
    await expect(legend).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(legend).toHaveCount(0)
    await button.focus()
    await page.keyboard.press('Enter')
    await expect(legend).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(legend).toHaveCount(0)
    await ctx.close()
  })

  test('the way back to Notes and Impact: the switch on desktop, the back arrow and the title menu on a phone', async ({ page }) => {
    await open(page, DESKTOP)
    await page.getByTestId('knowledge-view').getByRole('radio', { name: 'Impact' }).click()
    await expect(page).toHaveURL(/view=impact/)
    await page.getByRole('radio', { name: 'Map' }).click()
    await expect(page.getByTestId('map-bubble').first()).toBeVisible()
    await page.getByTestId('knowledge-view').getByRole('radio', { name: 'Notes' }).click()
    await expect(page).not.toHaveURL(/view=/)

    await page.setViewportSize(PHONE)
    await page.goto(rp('/knowledge?view=map'))
    await page.getByTestId('map-back-notes').click()
    await expect(page).not.toHaveURL(/view=/)
    await page.goto(rp('/knowledge?view=map'))
    await page.getByTestId('map-title').click()
    await page.getByTestId('map-view-impact').click()
    await expect(page).toHaveURL(/view=impact/)
  })
})
