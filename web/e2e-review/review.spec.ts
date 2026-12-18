import { expect, test, type Page } from '@playwright/test'
import fs from 'node:fs'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import type { AddressInfo } from 'node:net'
import { pathToFileURL } from 'node:url'

// The review bar of a published demo (docs/design-studio.md, "Published demos"), on a fixture demo with two screens, over http and
// from file://. Static pages: no mifal backend.
const KIT = path.resolve(process.cwd(), '..', 'server', 'src', 'mifal', 'seeds', 'design-kit')
const KEY = 'mifal-review:1014-fixture:a:3'
const FILE = 'review-1014-fixture-a-v3.json'
const BROWSE = '#screen=browse&state=empty'

let dir: string
let server: http.Server
let httpUrl: string
let fileUrl: string

test.beforeAll(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mifal-review-'))
  for (const f of ['index.html', 'mifal-demo.js']) fs.copyFileSync(path.join(process.cwd(), 'e2e-review', 'fixtures', f), path.join(dir, f))
  for (const f of ['review.js', 'review.css']) fs.copyFileSync(path.join(KIT, f), path.join(dir, f))
  const types: Record<string, string> = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' }
  server = http.createServer((req, res) => {
    const name = (req.url ?? '/').split('?')[0].replace(/^\/$/, '/index.html')
    const file = path.join(dir, path.basename(name))
    if (!fs.existsSync(file)) { res.statusCode = 404; res.end(); return }
    res.setHeader('Content-Type', types[path.extname(file)] ?? 'text/plain')
    res.end(fs.readFileSync(file))
  })
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r))
  httpUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}/index.html`
  fileUrl = pathToFileURL(path.join(dir, 'index.html')).href
})

test.afterAll(async () => {
  await new Promise<void>((r) => server.close(() => r()))
  fs.rmSync(dir, { recursive: true, force: true })
})

const ISO = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/
const SUBSET = /^(?:[a-z][a-z0-9-]*)?(?:#[A-Za-z][\w-]*)?(?:\.[A-Za-z_][\w-]*)*(?::nth-of-type\([1-9][0-9]{0,3}\))?$/

type Review = {
  kind: string; schema: number; ticket: number; slug: string; option: string; version: number; published_at: string; created_at: string
  rating: number | null; summary: string
  comments: Record<string, unknown>[]
}

function checkSchema(r: Review, comments: number) {
  expect(Object.keys(r).sort()).toEqual(['comments', 'created_at', 'kind', 'option', 'published_at', 'rating', 'schema', 'slug', 'summary', 'ticket', 'version'])
  expect(r).toMatchObject({ kind: 'mifal-demo-review', schema: 1, ticket: 1014, slug: '1014-fixture', option: 'a', version: 3, published_at: '2026-12-18T12:00:00Z' })
  expect(r.created_at).toMatch(ISO)
  expect(r.rating === null || (Number.isInteger(r.rating) && r.rating >= 1 && r.rating <= 5)).toBe(true)
  expect(r.summary.length).toBeLessThanOrEqual(4000)
  expect(r.comments).toHaveLength(comments)
  expect(r.comments.length).toBeLessThanOrEqual(200)
  const ids = new Set<string>()
  for (const c of r.comments) {
    expect(Object.keys(c).sort()).toEqual(['at', 'id', 'label', 'rx', 'ry', 'screen', 'selector', 'state', 'text', 'viewport'])
    expect(c.id).toMatch(/^c\d+$/)
    ids.add(c.id as string)
    expect(typeof c.screen).toBe('string')
    expect(typeof c.state).toBe('string')
    expect(c.viewport).toEqual({ w: expect.any(Number), h: expect.any(Number) })
    expect(c.at).toMatch(ISO)
    expect(typeof c.text).toBe('string')
    expect((c.text as string).length).toBeLessThanOrEqual(2000)
    if (c.selector === null) {
      expect([c.rx, c.ry, c.label]).toEqual([null, null, null])
    } else {
      expect((c.selector as string).split(' > ').every((p) => SUBSET.test(p))).toBe(true)
      for (const f of [c.rx, c.ry]) expect(f).toEqual(expect.any(Number))
      for (const f of [c.rx, c.ry] as number[]) { expect(f).toBeGreaterThanOrEqual(0); expect(f).toBeLessThanOrEqual(1) }
      expect(typeof c.label).toBe('string')
      expect((c.label as string).length).toBeLessThanOrEqual(200)
    }
  }
  expect(ids.size).toBe(r.comments.length)
}

async function commentOn(page: Page, target: string, text: string) {
  await page.getByRole('button', { name: 'Comment mode' }).click()
  await page.locator(target).click()
  await page.getByRole('textbox', { name: 'Comment text' }).fill(text)
  await page.getByRole('button', { name: 'Save comment' }).click()
  await page.keyboard.press('Escape')
}

async function commentOnScreen(page: Page, text: string) {
  await page.getByRole('button', { name: 'Comment mode' }).click()
  await page.getByRole('button', { name: 'Comment on this screen' }).click()
  await page.getByRole('textbox', { name: 'Comment text' }).fill(text)
  await page.getByRole('button', { name: 'Save comment' }).click()
  await page.keyboard.press('Escape')
}

async function downloadReview(page: Page): Promise<{ name: string; review: Review }> {
  await page.getByRole('button', { name: 'Finish review' }).click()
  const pending = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download the review file' }).click()
  const d = await pending
  const file = await d.path()
  return { name: d.suggestedFilename(), review: JSON.parse(fs.readFileSync(file, 'utf8')) as Review }
}

const stored = (page: Page) => page.evaluate((k) => JSON.parse(localStorage.getItem(k) ?? 'null'), KEY)

for (const mode of ['http', 'file'] as const) {
  test.describe(`over ${mode}`, () => {
    const url = () => (mode === 'http' ? httpUrl : fileUrl) + BROWSE

    test('an element and a screen comment survive a reload and Finish review downloads the file', async ({ page }) => {
      await page.goto(url())
      await commentOn(page, '#browse ul.list li >> nth=0', 'Make this row bigger')
      await commentOnScreen(page, 'The whole page is empty')
      await expect(page.locator('.mifal-review-marker')).toHaveCount(1)
      await expect(page.locator('.mifal-review-count')).toHaveText('2')

      await page.reload()
      await expect(page.locator('.mifal-review-marker')).toHaveCount(1)
      await expect(page.locator('.mifal-review-count')).toHaveText('2')

      await page.getByRole('button', { name: 'Finish review' }).click()
      await page.getByRole('textbox', { name: 'Overall comment' }).fill('Good start')
      await page.getByRole('button', { name: '4 stars' }).click()
      await expect(page.getByText('2 comments')).toBeVisible()
      await expect(page.getByRole('button', { name: 'Edit comment 2' })).toBeVisible() // the screen comment is listed in the panel
      const { name, review } = await downloadReview(page)
      expect(name).toBe(FILE)
      checkSchema(review, 2)
      expect(review.rating).toBe(4)
      expect(review.summary).toBe('Good start')
      const [el, scr] = review.comments
      expect(el).toMatchObject({ id: 'c1', screen: 'browse', state: 'empty', text: 'Make this row bigger', label: 'First folder' })
      expect(el.selector).toBe('#browse > ul.list > li:nth-of-type(1)')
      expect(scr).toMatchObject({ id: 'c2', screen: 'browse', state: 'empty', text: 'The whole page is empty', selector: null })
    })

    test('without stars the rating is null, and the same star again clears it', async ({ page }) => {
      await page.goto(url())
      await page.getByRole('button', { name: 'Finish review' }).click()
      await page.getByRole('button', { name: '3 stars' }).click()
      await page.getByRole('button', { name: '3 stars' }).click()
      const { review } = await downloadReview(page)
      checkSchema(review, 0)
      expect(review.rating).toBeNull()
    })

    test('markers follow the screen and the state', async ({ page }) => {
      await page.goto(url())
      await commentOn(page, '#browse ul.list li >> nth=1', 'Second row')
      const markers = page.locator('.mifal-review-marker')
      await expect(markers).toHaveCount(1)
      await page.evaluate(() => { location.hash = '#screen=home' })
      await expect(markers).toHaveCount(0)
      await page.evaluate(() => { location.hash = '#screen=browse&state=full' })
      await expect(markers).toHaveCount(0)
      await page.evaluate(() => { location.hash = '#screen=browse&state=empty' })
      await expect(markers).toHaveCount(1)
      // the element is gone: no marker, but the comment stays
      await page.evaluate(() => document.querySelectorAll('#browse ul.list li')[1].remove())
      await page.evaluate(() => window.dispatchEvent(new Event('resize')))
      await expect(markers).toHaveCount(0)
      expect((await stored(page)).comments).toHaveLength(1)
      // the panel still lists it, says why it has no marker, and lets the tester delete it
      await page.getByRole('button', { name: 'Finish review' }).click()
      await expect(page.getByRole('button', { name: 'Edit comment 1' })).toContainText('element not found')
      await page.evaluate(() => { location.hash = '#screen=home' })
      await expect(page.getByRole('button', { name: 'Edit comment 1' })).toContainText('other screen')
      await page.getByRole('button', { name: 'Edit comment 1' }).click()
      await page.getByRole('button', { name: 'Delete comment' }).click()
      expect((await stored(page)).comments).toHaveLength(0)
    })

    test('deleting a comment removes it from storage and from the file', async ({ page }) => {
      await page.goto(url())
      await commentOn(page, '#browse ul.list li >> nth=0', 'one')
      await commentOnScreen(page, 'two')
      expect((await stored(page)).comments).toHaveLength(2)
      await page.locator('.mifal-review-marker').click()
      await page.getByRole('button', { name: 'Delete comment' }).click()
      await expect(page.locator('.mifal-review-marker')).toHaveCount(0)
      expect((await stored(page)).comments.map((c: { text: string }) => c.text)).toEqual(['two'])
      const { review } = await downloadReview(page)
      checkSchema(review, 1)
      expect(review.comments[0].text).toBe('two')
    })

    test('Esc leaves comment mode and then clicks reach the demo', async ({ page }) => {
      await page.goto(mode === 'http' ? httpUrl : fileUrl)
      await page.getByRole('button', { name: 'Comment mode' }).click()
      await page.locator('#go').click()
      await expect(page.locator('#clicks')).toHaveText('0') // the click did not reach the demo
      await expect(page.getByRole('dialog', { name: 'New comment' })).toBeVisible()
      await page.keyboard.press('Escape') // closes the box
      await page.keyboard.press('Escape') // leaves the mode
      await expect(page.getByRole('button', { name: 'Comment mode' })).toHaveAttribute('aria-pressed', 'false')
      await page.locator('#go').click()
      await expect(page.locator('#clicks')).toHaveText('1')
    })

    test('at 360 px: no sideways scroll, 44 px targets, one line, the box stays on screen', async ({ page }) => {
      await page.setViewportSize({ width: 360, height: 740 })
      await page.goto(url())
      await page.getByRole('button', { name: 'Comment mode' }).click()
      const bar = page.locator('.mifal-review-bar .mifal-review-btn')
      const boxes = await bar.evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); return { top: r.top, right: r.right, height: r.height, width: r.width } }))
      expect(boxes.length).toBeGreaterThanOrEqual(4)
      for (const b of boxes) {
        expect(b.height).toBeGreaterThanOrEqual(44)
        expect(b.width).toBeGreaterThanOrEqual(44)
        expect(b.right).toBeLessThanOrEqual(360)
        expect(Math.abs(b.top - boxes[0].top)).toBeLessThanOrEqual(1) // one line
      }
      await page.locator('#browse ul.list li >> nth=1').click({ position: { x: 5, y: 5 } })
      const box = page.getByRole('dialog', { name: 'New comment' })
      await expect(box).toBeVisible()
      const r = (await box.boundingBox())!
      expect(r.x).toBeGreaterThanOrEqual(0)
      expect(r.x + r.width).toBeLessThanOrEqual(360)
      expect(r.y + r.height).toBeLessThanOrEqual(740)
      for (const b of await box.getByRole('button').all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44)
      await page.getByRole('textbox', { name: 'Comment text' }).fill('narrow')
      await page.getByRole('button', { name: 'Save comment' }).click()
      await page.keyboard.press('Escape')
      await page.getByRole('button', { name: 'Finish review' }).click()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)
    })
  })
}
