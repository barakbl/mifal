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

test('a feature picture keeps its place free before it loads, so a header link lands on its section', async ({ page }) => {
  await page.route('**/img/*.png', () => {}) // the pictures never arrive
  await page.goto(PAGE, { waitUntil: 'domcontentloaded' })
  const shots = page.locator('.feature-shot img')
  const heights = await shots.evaluateAll((els) => els.map((el) => el.getBoundingClientRect().height))
  expect(heights.length).toBeGreaterThan(0)
  expect(Math.min(...heights)).toBeGreaterThan(100)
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

test('the screenshot carousel moves with buttons, chips, arrow keys and a swipe', async ({ page }) => {
  await page.goto(PAGE)
  const root = page.locator('[data-carousel="shots"]')
  const slides = root.locator('[data-track] > li')
  const count = root.locator('.count')
  const n = await slides.count()
  expect(n).toBeGreaterThanOrEqual(10)
  await root.scrollIntoViewIfNeeded()
  await expect(count).toHaveText(`1 / ${n}`)
  const next = root.getByRole('button', { name: 'Show the next screenshot' })
  const prev = root.getByRole('button', { name: 'Show the previous screenshot' })
  for (const b of [next, prev]) {
    const box = (await b.boundingBox())!
    expect(box.width).toBeGreaterThanOrEqual(44)
    expect(box.height).toBeGreaterThanOrEqual(44)
  }
  await next.click()
  await expect(count).toHaveText(`2 / ${n}`)
  await expect(slides.nth(1)).toBeInViewport({ ratio: 0.9 })
  await prev.click()
  await expect(count).toHaveText(`1 / ${n}`)
  await prev.click()
  await expect(count).toHaveText(`${n} / ${n}`) // wraps
  await expect(slides.nth(n - 1)).toBeInViewport({ ratio: 0.9 })
  // a named chip jumps to its slide, and the arrow keys move from there
  const third = (await slides.nth(2).getAttribute('data-title'))!
  await root.locator('.chips').getByRole('button', { name: third, exact: true }).click()
  await expect(count).toHaveText(`3 / ${n}`)
  await expect(root.locator('.chips [aria-current="true"]')).toHaveText(third)
  await expect(slides.nth(2)).toBeInViewport({ ratio: 0.9 })
  await page.keyboard.press('ArrowRight')
  await expect(count).toHaveText(`4 / ${n}`)
  await expect(slides.nth(3)).toBeInViewport({ ratio: 0.9 })
  // a swipe scrolls the row itself (scroll-snap): the counter follows, and only the shown slide is reachable
  await root.locator('[data-track]').evaluate((el) => el.scrollTo({ left: (el.children[6] as HTMLElement).offsetLeft, behavior: 'instant' }))
  await expect(count).toHaveText(`7 / ${n}`)
  expect(await slides.evaluateAll((els) => els.map((e) => (e as HTMLElement).inert))).toEqual([...Array(n)].map((_, i) => i !== 6))
  // a click opens that screen in the lightbox
  await slides.nth(6).locator('a.shot').click()
  await expect(page.locator('#lightbox .bar p')).toHaveText((await slides.nth(6).getAttribute('data-title'))!)
})

// The films live on the media site (docs/site.md): the tests serve a two-second clip in their place.
const MEDIA = 'https://barakbl.github.io/mifal-media/'
const CLIP = path.resolve(process.cwd(), 'e2e/fixtures/site/film.webm')

test('the video plays muted once in view, follows the theme and pauses with its button', async ({ page }) => {
  const asked: string[] = []
  await page.route(`${MEDIA}**`, (route) => {
    asked.push(route.request().url())
    return route.fulfill({ path: CLIP, contentType: 'video/webm' })
  })
  await page.goto(PAGE)
  const film = page.locator('.film').first()
  const video = film.locator('video')
  // only the visitor's theme is left, WebM first, and nothing loads before the film is in view
  expect(await video.locator('source').evaluateAll((els) => els.map((e) => e.getAttribute('src')))).toEqual([
    `${MEDIA}idea-to-page-light.webm`,
    `${MEDIA}idea-to-page-light.mp4`,
  ])
  await film.scrollIntoViewIfNeeded()
  await expect(film).toHaveClass(/is-playing/)
  expect(asked.every((u) => u.includes('idea-to-page-light'))).toBe(true)
  expect(await video.evaluate((v) => (v as HTMLVideoElement).muted)).toBe(true)
  await expect(film.locator('.film-play')).toBeHidden()
  const pause = film.getByRole('button', { name: 'Pause the video' })
  const box = (await pause.boundingBox())!
  expect(box.width).toBeGreaterThanOrEqual(44)
  expect(box.height).toBeGreaterThanOrEqual(44)
  await pause.click()
  await expect(film).toHaveClass(/is-paused/)
  expect(await video.evaluate((v) => (v as HTMLVideoElement).paused)).toBe(true)
  // out of view and back: it stays paused, as the visitor left it
  await page.locator('#install').scrollIntoViewIfNeeded()
  await film.scrollIntoViewIfNeeded()
  await expect(film.getByRole('button', { name: 'Play the video' })).toBeVisible()
  expect(await video.evaluate((v) => (v as HTMLVideoElement).paused)).toBe(true)
  await film.getByRole('button', { name: 'Play the video' }).click()
  await expect(film.getByRole('button', { name: 'Pause the video' })).toBeVisible()
})

test('with reduced motion the video waits for its play button, in the dark film', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true, reducedMotion: 'reduce', colorScheme: 'dark' })
  const page = await context.newPage()
  await page.route(`${MEDIA}**`, (route) => route.fulfill({ path: CLIP, contentType: 'video/webm' }))
  await page.goto(PAGE)
  const film = page.locator('.film').first()
  const video = film.locator('video')
  expect(await video.locator('source').evaluateAll((els) => els.map((e) => e.getAttribute('src')))).toEqual([
    `${MEDIA}idea-to-page-dark.webm`,
    `${MEDIA}idea-to-page-dark.mp4`,
  ])
  await film.scrollIntoViewIfNeeded()
  const play = film.getByRole('link', { name: /^Play the video/ })
  await expect(play).toBeVisible()
  await expect(play).toHaveAttribute('href', `${MEDIA}idea-to-page-dark.mp4`)
  expect(await video.evaluate((v) => (v as HTMLVideoElement).paused)).toBe(true)
  await play.click()
  await expect(film).toHaveClass(/is-playing/)
  await context.close()
})

test('the video carousel moves between the two films and plays only the one shown', async ({ page }) => {
  const asked: string[] = []
  await page.route(`${MEDIA}**`, (route) => {
    asked.push(route.request().url())
    return route.fulfill({ path: CLIP, contentType: 'video/webm' })
  })
  await page.goto(PAGE)
  const root = page.locator('[data-carousel="films"]')
  const films = root.locator('.film')
  await expect(films).toHaveCount(2)
  await root.scrollIntoViewIfNeeded()
  await expect(root.locator('.count')).toHaveText('1 / 2')
  await expect(films.nth(0)).toHaveClass(/is-playing/)
  expect(asked.some((u) => u.includes('cli-ui'))).toBe(false)
  await root.getByRole('button', { name: 'Show the next video' }).click()
  await expect(root.locator('.count')).toHaveText('2 / 2')
  await expect(films.nth(1)).toBeInViewport({ ratio: 0.9 })
  await expect(films.nth(1)).toHaveClass(/is-playing/)
  expect(await films.nth(0).locator('video').evaluate((v) => (v as HTMLVideoElement).paused)).toBe(true)
})

test('when the media site is down the poster stays, without buttons', async ({ page }) => {
  await page.route(`${MEDIA}**`, (route) => route.fulfill({ status: 404, body: 'not found' }))
  await page.goto(PAGE)
  const film = page.locator('.film').first()
  await film.scrollIntoViewIfNeeded()
  await expect(film).toHaveClass(/no-video/)
  await expect(film.locator('.film-poster img')).toBeVisible()
  await expect(film.locator('.film-play')).toBeHidden()
  await expect(film.locator('.film-toggle')).toBeHidden()
})

const PROMPT = 'Install mifal for me: follow https://mifal.app/agents/install.md'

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
