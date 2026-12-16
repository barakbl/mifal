import { expect, test } from '@playwright/test'
import { pathToFileURL } from 'node:url'
import path from 'node:path'

// The public homepage (public/, docs/site.md) on a phone. Static page: no backend needed.
const PAGE = pathToFileURL(path.resolve(process.cwd(), '../public/index.html')).href

test.use({ viewport: { width: 390, height: 800 }, hasTouch: true })

test('the header nav stays reachable on a phone with 44 px targets', async ({ page }) => {
  await page.goto(PAGE)
  for (const name of ['Screenshots', 'Install']) {
    const link = page.locator('.top nav').getByRole('link', { name })
    await expect(link).toBeInViewport({ ratio: 1 })
    const box = (await link.boundingBox())!
    expect(box.x + box.width).toBeLessThanOrEqual(390)
    expect(box.width).toBeGreaterThanOrEqual(44)
    expect(box.height).toBeGreaterThanOrEqual(44)
  }
  const copy = (await page.locator('button.copy').first().boundingBox())!
  expect(copy.width).toBeGreaterThanOrEqual(44)
  expect(copy.height).toBeGreaterThanOrEqual(44)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)
})

test('the lightbox moves with buttons, arrow keys and swipe', async ({ page }) => {
  await page.goto(PAGE)
  const links = page.locator('a.shot')
  const n = await links.count()
  const titles = await links.evaluateAll((els) => els.map((e) => (e as HTMLElement).dataset.title))
  await links.first().click()
  const box = page.locator('#lightbox')
  const title = box.locator('.bar p')
  await expect(box).toHaveAttribute('open', '')
  await expect(title).toHaveText(titles[0]!)
  await box.getByRole('button', { name: 'Next screenshot' }).click()
  await expect(title).toHaveText(titles[1]!)
  await page.keyboard.press('ArrowRight')
  await expect(title).toHaveText(titles[2 % n]!)
  await page.keyboard.press('ArrowLeft')
  await expect(title).toHaveText(titles[1]!)
  await box.getByRole('button', { name: 'Previous screenshot' }).click()
  await expect(title).toHaveText(titles[0]!)
  await box.getByRole('button', { name: 'Previous screenshot' }).click()
  await expect(title).toHaveText(titles[n - 1]!) // wraps
  await box.locator('.view').evaluate((el) => {
    const fire = (type: string, x: number) =>
      el.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: 100, bubbles: true, pointerId: 1 }))
    fire('pointerdown', 200)
    fire('pointerup', 80)
  })
  await expect(title).toHaveText(titles[0]!)
})

test('the phone screenshot keeps its own aspect ratio', async ({ page }) => {
  await page.goto(PAGE)
  const img = page.locator('.phone .shot img').first()
  await img.scrollIntoViewIfNeeded()
  await expect.poll(() => img.evaluate((el) => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
  const r = await img.evaluate((el) => {
    const i = el as HTMLImageElement
    const b = i.getBoundingClientRect()
    return { shown: b.width / b.height, natural: i.naturalWidth / i.naturalHeight }
  })
  expect(Math.abs(r.shown - r.natural)).toBeLessThan(0.02)
})

const PROMPT = 'Install mifal for me: follow https://barakbl.github.io/mifal/agents/install.md'

test('the Ask Claude card copies the exact prompt and the hero jumps to it', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.goto(PAGE)
  await expect(page.locator('.cta').getByRole('link', { name: 'Install with Claude' })).toHaveAttribute('href', '#ask-claude')
  const card = page.locator('#ask-claude')
  const button = card.locator('button.copy')
  const box = (await button.boundingBox())!
  expect(box.width).toBeGreaterThanOrEqual(44)
  expect(box.height).toBeGreaterThanOrEqual(44)
  await button.click()
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(PROMPT)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)
})
