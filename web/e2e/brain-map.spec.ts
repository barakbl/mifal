// The Knowledge page's Map tab (#870, design 867): one repo's notes as boxes on a zoomable canvas. The map API answers
// from a stateful stub (GET /brain/map, PUT /brain/map/positions) so a 12-note repo, a 300-note repo, an empty brain,
// a held request and a 500 are one `route` away; the server side is covered by server/tests/test_brain_map.py.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Locator, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const REPO = 'acme/app'
const SCREEN = 'map-one-repo'

interface Note { id: string; path: string; title: string; type: string; kind: string; cluster: string; is_hub: boolean; is_topic: boolean; repos: string[]; sources: string[]; verified: string; updated: string; team: boolean; summary: string; backlinks: number; stale: boolean; shown: number; inlined: number; opened: number; cited: number; last_used: string | null; paths: string[]; pending: boolean; health: string[] }
interface Pos { x: number; y: number }

const FOLDERS = [['gotcha', 'gotchas'], ['convention', 'conventions'], ['decision', 'decisions'], ['how-to-run', 'how-to-run'], ['topic', 'topics']] as const
const TITLES: Record<string, string[]> = {
  gotcha: ['uv sync needs the lockfile', 'Port 8790 is taken by the e2e server', 'Run pytest with MIFAL_BIND_HOST unset', 'macOS sed needs an empty backup argument'],
  convention: ['New schemas go in their own module', 'Tests never touch the real home', 'Commit messages are phase-oriented prose'],
  decision: ['Positions are saved per repo', 'The vault stays read-only for the UI', 'One canvas library for every graph'],
  'how-to-run': ['Start the dev server', 'Run the web tests'],
  topic: ['How the librarian works', 'Approval modes'],
}

function note(id: string, cluster: string, title: string, i: number): Note {
  const hub = cluster === 'hub'
  return {
    id, path: `${id}.md`, title, type: hub ? 'hub' : cluster, kind: hub || cluster === 'topic' ? '' : ['decision', 'convention', 'environment', 'test-howto'][i % 4], cluster,
    is_hub: hub, is_topic: cluster === 'topic', repos: [REPO], sources: hub ? [] : [`run-${i % 5}`], verified: '2026-11-20', updated: i % 6 === 2 ? new Date().toISOString() : '2026-11-20', team: false, summary: '',
    paths: hub ? [] : [`server/src/m${i % 4}.py`], pending: i % 9 === 4,
    backlinks: i % 3, stale: i % 7 === 3, shown: 5 + (i % 7), inlined: i % 3, opened: hub ? 9 : [0, 3, 20][i % 3], cited: hub ? 3 : [0, 1, 6][i % 3], last_used: '2026-12-01T10:00:00Z', health: [],
  }
}

function fixture(count: number) {
  const hub = note(`repos/${REPO}/_hub`, 'hub', 'Hub: how to work in acme/app', 0)
  const notes = [hub]
  const links: { src: string; dst: string; broken: boolean }[] = []
  for (let i = 0; i < count; i++) {
    const [cluster, folder] = FOLDERS[i % FOLDERS.length]
    const titles = TITLES[cluster]
    const id = cluster === 'topic' ? `topics/t${i}` : `repos/${REPO}/${folder}/n${String(i).padStart(3, '0')}`
    notes.push(note(id, cluster, `${titles[Math.floor(i / FOLDERS.length) % titles.length]}${i >= 15 ? ` (${i})` : ''}`, i + 1))
    links.push({ src: hub.id, dst: id, broken: false })
    if (i > 5) links.push({ src: id, dst: notes[i - 4].id, broken: false })
  }
  links.push({ src: notes[1].id, dst: '?nowhere', broken: true })
  // pairs of notes opened in the same step: some used together more often than others
  const together = [1, 2, 3, 4, 5, 6].filter((i) => notes[i + 3]).flatMap((i) => [{ a: notes[i].id, b: notes[i + 3].id, weight: 1 + (i % 4) * 3 }])
  // the server flags the notes (brain_map._health); the fixture does the same from the same fields
  const broken = new Set(links.filter((l) => l.broken).map((l) => l.src))
  const week = 7 * 24 * 3600 * 1000
  for (const n of notes) {
    if (n.is_hub) continue
    if (n.stale) n.health.push('stale')
    if (n.pending) n.health.push('pending')
    if (broken.has(n.id)) n.health.push('broken')
    if (n.opened === 0 && n.cited === 0 && n.inlined === 0 && n.shown > 0) n.health.push('never')
    if (Date.now() - Date.parse(n.updated) <= week) n.health.push('new')
  }
  return { repo: REPO, notes, links, together }
}

/** Every repo of the vault: each repo's notes under `repos/<name>/`, their topics shared (`topics/…`). */
function wholeFixture(repos: { name: string; count: number }[]): MapData {
  const notes: Note[] = []
  const links: { src: string; dst: string; broken: boolean }[] = []
  const together: unknown[] = []
  repos.forEach(({ name, count }, r) => {
    const one = JSON.parse(JSON.stringify(fixture(count)).replaceAll(REPO, name).replaceAll('topics/t', `topics/r${r}-t`)) as ReturnType<typeof fixture>
    notes.push(...one.notes)
    links.push(...one.links)
    together.push(...(one.together as unknown[]))
  })
  return { repo: REPO, notes, links, together }
}

type Mode = 'ok' | 'error' | 'hold'
type MapData = { repo: string; notes: Note[]; links: unknown[]; together?: unknown[] }
async function stubMap(page: Page, data: MapData, mode: Mode = 'ok', whole?: MapData) {
  const positions: Record<string, Pos> = {}
  const calls: string[] = []
  let release: () => void = () => undefined
  const held = new Promise<void>((r) => { release = r })
  let failing = mode === 'error'
  await page.route('**/brain/map', async (route) => {
    calls.push(route.request().method())
    if (mode === 'hold') await held
    if (failing) return route.fulfill({ status: 500, json: { detail: 'The brain index could not be read.' } })
    return route.fulfill({ json: { ...data, positions } })
  })
  // `?scope=whole`: every repo, no saved positions (the glob above does not match a URL with a query)
  await page.route(/\/brain\/map\?scope=whole$/, async (route) => {
    calls.push(`${route.request().method()} whole`)
    return route.fulfill({ json: { ...(whole ?? data), scope: 'whole', positions: {} } })
  })
  await page.route('**/brain/map/positions', async (route) => {
    calls.push(route.request().method())
    const body = route.request().postDataJSON() as { positions: Record<string, Pos | null> }
    for (const [id, p] of Object.entries(body.positions)) { if (p) positions[id] = p; else delete positions[id] }
    return route.fulfill({ json: positions })
  })
  return { positions, calls, release, recover: () => { failing = false } }
}

const openMap = (page: Page) => page.goto(rp('/knowledge?view=map'))
const notes = (page: Page) => page.getByTestId('map-note')
const flowPos = async (loc: Locator): Promise<Pos> => {
  const t = (await loc.getAttribute('style')) ?? ''
  const m = /translate\((-?[\d.]+)px,\s*(-?[\d.]+)px\)/.exec(t)
  if (!m) throw new Error(`no transform in ${t}`)
  return { x: Number(m[1]), y: Number(m[2]) }
}
const zoomOf = (page: Page) => page.locator('.react-flow__viewport').evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).a)

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

/** The page as it is now at 360 and desktop, light and dark. `requirements` all point at the same pictures. */
async function shoot(page: Page, requirements: string[], state: string, ready: () => Promise<void>, screen = SCREEN) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${screen}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      for (const requirement of requirements) record({ requirement, screen, state, viewport: v.name, theme, file })
    }
  }
}

const fit = async (page: Page) => {
  const before = await zoomOf(page)
  await page.getByTestId('map-fit').click()
  await expect.poll(() => zoomOf(page)).not.toBe(before)
}
/** The viewport has stopped moving (a fit or a zoom animates). */
const settled = async (page: Page) => {
  let last = ''
  let same = 0
  await expect.poll(async () => {
    const t = await page.locator('.react-flow__viewport').evaluate((el) => getComputedStyle(el).transform)
    same = t === last ? same + 1 : 0
    last = t
    return same
  }, { intervals: [120] }).toBeGreaterThanOrEqual(3)
}
const zoomIn = async (page: Page, times: number) => {
  for (let i = 0; i < times; i++) {
    const before = await zoomOf(page)
    await page.getByRole('button', { name: 'Zoom in' }).click()
    await expect.poll(() => zoomOf(page)).toBeGreaterThan(before)
  }
}

const bubbles = (page: Page) => page.getByTestId('map-bubble')
const clusterBubbles = (page: Page) => page.locator('[data-testid="map-bubble"][data-kind="cluster"]')
/** The canvas on screen, so a picture of the page shows the whole map. */
const showCanvas = (page: Page) => page.evaluate(() => document.querySelector('.react-flow')?.scrollIntoView({ block: 'center' }))
const zoomLabel = (page: Page) => page.getByTestId('map-zoom-label')
/** From the opening view (circles) to every box of the repo on the screen. */
const openNotes = async (page: Page) => {
  await expect(clusterBubbles(page).first()).toBeVisible()
  await clusterBubbles(page).first().click()
  await expect(notes(page).first()).toBeVisible()
  await settled(page)
  await page.getByTestId('map-fit').click()
  await settled(page)
}
const openMapNotes = async (page: Page) => { await openMap(page); await openNotes(page) }

/** The fixture with health flags on notes, by their place in the list (0 is the hub). */
function flagged(count: number, flags: Record<number, string[]>) {
  const data = fixture(count)
  for (const n of data.notes) n.health = [] // only the flags given here count
  for (const [i, health] of Object.entries(flags)) data.notes[Number(i)].health = health
  return data
}
const STRIP = 'health-summary-strip'
const BOXES = 'note-health-on-boxes'
const MIXED = { 1: ['stale', 'broken'], 2: ['stale'], 3: ['pending'], 4: ['never'], 5: ['never', 'new'], 6: ['new'], 7: ['pending'] }
const refit = async (page: Page) => { await page.getByTestId('map-fit').click(); await settled(page) }

test.describe('brain map', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R59 the Map tab sits next to the note list', async ({ page }) => {
    await stubMap(page, fixture(12))
    await page.goto(rp('/knowledge'))
    const tabs = page.getByTestId('knowledge-view')
    await expect(tabs.getByRole('radio')).toHaveText(['Notes', 'Map', 'Impact'])
    await expect(page.getByTestId('knowledge-map')).toHaveCount(0)
    await tabs.getByRole('radio', { name: 'Map' }).click()
    await expect(page.getByTestId('knowledge-map')).toBeVisible()
    await expect(page).toHaveURL(/view=map/)
    await page.reload()
    await expect(page.getByTestId('knowledge-map')).toBeVisible() // a reload keeps the tab
    await tabs.getByRole('radio', { name: 'Notes' }).click()
    await expect(page.getByTestId('knowledge-map')).toHaveCount(0)
  })

  test('R1 default view: the hub circle in the middle, a circle per type around it, link counts on the lines', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMap(page)
    await expect(bubbles(page)).toHaveCount(6) // _hub and five types
    await expect(notes(page)).toHaveCount(0) // no boxes at first
    await expect(zoomLabel(page)).toHaveText('Clusters')
    await expect(page.getByTestId('map-hint')).toContainText('Tap a cluster to zoom into its notes')
    await expect(page.getByTestId('map-link-count').first()).toBeAttached()
    const hub = page.locator('[data-testid="map-bubble"][data-kind="hub"]')
    await expect(hub).toContainText('_hub')
    await expect(hub).toContainText('acme/app')
    await expect(hub).toContainText('12 notes')
    const mid = (await hub.boundingBox())!
    for (const b of await clusterBubbles(page).all()) {
      const r = (await b.boundingBox())!
      expect(Math.hypot(r.x - mid.x, r.y - mid.y)).toBeGreaterThan(mid.width * 0.9) // the types sit around the hub, not on it
      await expect(b).toContainText(/\d/)
      await expect(b).toContainText(/stale|broken|pending|unopened|healthy/)
    }
    const counts = await page.getByTestId('map-link-count').allTextContents()
    expect(counts.every((c) => Number(c) > 0)).toBe(true)
    expect(await noHorizontalScroll(page)).toBe(true)
    await shoot(page, ['R1'], 'default-view', async () => { await showCanvas(page); await page.getByTestId('map-fit').click(); await settled(page); await expect(bubbles(page).first()).toBeInViewport() })
  })

  test('R2 zoomed out, all clusters; R47 the cluster of each note', async ({ page }) => {
    await stubMap(page, fixture(40))
    await openMap(page)
    await clusterBubbles(page).first().click()
    await expect(notes(page).first()).toBeVisible()
    await expect(zoomLabel(page)).toHaveText(/^\d+%$/) // zoomed in: a percentage
    await page.getByTestId('map-fit').click() // all the boxes
    await settled(page)
    await expect(page.getByTestId('map-cluster')).toHaveCount(5)
    for (const c of await page.getByTestId('map-cluster').all()) await expect(c).toBeInViewport()
    await page.getByRole('button', { name: 'Zoom out' }).click() // out of the boxes: the clusters
    await expect(zoomLabel(page)).toHaveText('Clusters')
    await expect(bubbles(page)).toHaveCount(6)
    await shoot(page, ['R2', 'R47'], 'zoomed-out-all-clusters', async () => { await showCanvas(page); await page.getByTestId('map-fit').click(); await settled(page); await expect(zoomLabel(page)).toHaveText('Clusters') })
  })

  test('R3 zoomed in, readable boxes in a labelled cluster frame; R46 type, kind and title', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMap(page)
    const gotchas = page.locator('[data-testid="map-bubble"][data-cluster="gotcha"]')
    await gotchas.click()
    const box = page.locator('[data-testid="map-note"][data-lod="0"]').first()
    await expect(box).toBeVisible()
    await settled(page)
    await expect(box.getByTestId('map-note-kind')).toBeVisible()
    await expect(box).toContainText(/opened/)
    await expect(box).toContainText(/cited/)
    await expect(zoomLabel(page)).toHaveText(/^\d+%$/)
    const frame = page.locator('[data-testid="map-cluster"][data-cluster="gotcha"]')
    await expect(frame).toContainText('Gotchas')
    await expect(frame).toContainText(/Gotchas\s*3/) // the notes in it
    await expect(page.getByTestId('map-back-clusters')).toBeVisible()
    await shoot(page, ['R3', 'R46'], 'zoomed-in-readable-boxes', async () => {
      // a resize leaves the camera where it was: open the cluster again for the new size
      await page.getByTestId('map-back-clusters').click()
      await gotchas.click()
      await expect(box).toBeVisible()
      await settled(page)
      await showCanvas(page)
      await expect(frame).toBeVisible()
    })
    await page.getByTestId('map-back-clusters').click()
    await expect(zoomLabel(page)).toHaveText('Clusters')
    await expect(notes(page)).toHaveCount(0)
  })

  test('zooming in with the wheel past the circles opens the boxes, and zooming out goes back', async ({ page }) => {
    await stubMap(page, fixture(12))
    await page.setViewportSize({ width: 1280, height: 860 })
    await openMap(page)
    await expect(bubbles(page)).toHaveCount(6)
    const at = (await page.locator('.react-flow__pane').boundingBox())!
    await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2)
    await expect.poll(async () => { await page.mouse.wheel(0, -400); return notes(page).count() }, { intervals: [200], timeout: 20_000 }).toBeGreaterThan(0)
    await settled(page)
    await expect(zoomLabel(page)).toHaveText(/^\d+%$/)
    await page.getByTestId('map-fit').click()
    await settled(page)
    await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2) // the fit button had the pointer
    await expect.poll(async () => { await page.mouse.wheel(0, 600); return bubbles(page).count() }, { intervals: [300], timeout: 20_000 }).toBe(6)
    await expect(zoomLabel(page)).toHaveText('Clusters')
  })

  test('R4 empty brain: a new repo', async ({ page }) => {
    await stubMap(page, { repo: 'acme/new-service', notes: [], links: [] })
    await openMap(page)
    const empty = page.getByTestId('map-empty')
    await expect(empty).toContainText('No notes yet')
    await expect(empty).toContainText('acme/new-service')
    await expect(page.locator('.react-flow')).toHaveCount(0)
    await shoot(page, ['R4'], 'empty-brain', async () => { await expect(empty).toBeVisible() })
  })

  test('R5 a repo with 300 notes: circles, not 300 boxes, when zoomed out; the boxes drawn are only those on screen; R68', async ({ page }) => {
    await stubMap(page, fixture(299))
    await openMap(page)
    await expect(bubbles(page)).toHaveCount(6) // _hub and five types: the DOM does not hold 300 boxes
    await expect(notes(page)).toHaveCount(0)
    await expect(zoomLabel(page)).toHaveText('Clusters')
    const sizes = await clusterBubbles(page).evaluateAll((els) => els.map((e) => Number(e.getAttribute('data-count'))))
    expect(sizes.sort()).toEqual([59, 60, 60, 60, 60]) // 299 notes in five types
    await expect(page.locator('[data-testid="map-bubble"][data-kind="hub"]')).toContainText('299 notes')
    expect(await noHorizontalScroll(page)).toBe(true)
    await shoot(page, ['R5', 'R68'], 'a-repo-with-300-notes', async () => { await showCanvas(page); await page.getByTestId('map-fit').click(); await settled(page) })
    await clusterBubbles(page).first().click()
    await expect(notes(page).first()).toBeVisible()
    await settled(page)
    const drawn = await notes(page).count()
    expect(drawn).toBeGreaterThan(0)
    expect(drawn).toBeLessThan(300) // the boxes off screen are not in the page
    await expect(page.locator('[data-testid="map-note"][data-lod="0"], [data-testid="map-note"][data-lod="1"]').first()).toBeVisible()
  })

  test('R6 loading', async ({ page }) => {
    const stub = await stubMap(page, fixture(12), 'hold')
    await openMap(page)
    const loading = page.getByTestId('map-loading')
    await expect(loading).toContainText('Loading the brain map for')
    await shoot(page, ['R6'], 'loading', async () => { await expect(loading).toBeVisible() })
    stub.release()
    await expect(bubbles(page).first()).toBeVisible()
    await expect(loading).toHaveCount(0)
  })

  test('R7 error, and Retry brings the map back', async ({ page }) => {
    const stub = await stubMap(page, fixture(12), 'error')
    await openMap(page)
    const error = page.getByTestId('map-error')
    await expect(error).toContainText('Could not load the brain map')
    await expect(error).toContainText('The brain index could not be read.')
    await shoot(page, ['R7'], 'error', async () => { await expect(error).toBeVisible() })
    stub.recover()
    await error.getByRole('button', { name: 'Retry' }).click()
    await expect(bubbles(page).first()).toBeVisible()
  })

  test('R62 drag a box, it stays where it was put after a reload; fit to screen; reset layout', async ({ page }) => {
    const stub = await stubMap(page, fixture(12))
    await openMapNotes(page)
    const id = 'repos/acme/app/gotchas/n000'
    const node = page.locator(`.react-flow__node[data-id="${id}"]`)
    const before = await flowPos(node)
    const b = (await node.boundingBox())!
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2)
    await page.mouse.down()
    await page.mouse.move(b.x + b.width / 2 + 90, b.y + b.height / 2 + 60, { steps: 8 })
    await page.mouse.up()
    await expect.poll(() => stub.positions[id]).toBeTruthy()
    const moved = await flowPos(node)
    expect(moved).not.toEqual(before)
    expect(stub.positions[id]).toEqual({ x: Math.round(moved.x), y: Math.round(moved.y) })
    await page.reload()
    await openNotes(page)
    const again = await flowPos(page.locator(`.react-flow__node[data-id="${id}"]`))
    expect(again).toEqual({ x: Math.round(moved.x), y: Math.round(moved.y) })
    await zoomIn(page, 2)
    await fit(page)
    await expect(notes(page)).toHaveCount(13)
    await page.getByTestId('map-reset').click()
    await expect.poll(() => Object.keys(stub.positions).length).toBe(0)
    await expect.poll(async () => flowPos(page.locator(`.react-flow__node[data-id="${id}"]`))).toEqual(before)
  })

  test('R62 pan and zoom with the mouse wheel and a drag on the background', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMapNotes(page)
    const canvas = page.locator('.react-flow')
    const z0 = await zoomOf(page)
    const box = (await canvas.boundingBox())!
    await page.mouse.move(box.x + box.width * 0.3, box.y + box.height - 30) // the corners with the crumb, the legend button and the controls are panels
    await page.mouse.wheel(0, -400)
    await expect.poll(() => zoomOf(page)).toBeGreaterThan(z0)
    const t0 = await page.locator('.react-flow__viewport').evaluate((el) => getComputedStyle(el).transform)
    await page.mouse.down()
    await page.mouse.move(box.x + box.width * 0.3 + 90, box.y + box.height - 90, { steps: 6 })
    await page.mouse.up()
    await expect.poll(() => page.locator('.react-flow__viewport').evaluate((el) => getComputedStyle(el).transform)).not.toBe(t0)
  })

  test('R63 colour is the type, size is how much agents use the note', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    const info = await notes(page).evaluateAll((els) => els.map((e) => ({
      type: e.getAttribute('data-type'), size: Number(e.getAttribute('data-size')), w: e.getBoundingClientRect().width,
      color: getComputedStyle(e).getPropertyValue('--tc'),
    })))
    expect(new Set(info.map((i) => i.type)).size).toBeGreaterThanOrEqual(5)
    for (const t of new Set(info.map((i) => i.type))) expect(new Set(info.filter((i) => i.type === t).map((i) => i.color)).size).toBe(1)
    expect(new Set(info.map((i) => i.color)).size).toBe(new Set(info.map((i) => i.type)).size) // one colour per type
    expect(new Set(info.map((i) => i.size)).size).toBeGreaterThan(1)
    const small = info.find((i) => i.size === 1)!
    const big = info.find((i) => i.size === 3)!
    expect(big.w).toBeGreaterThan(small.w)
  })

  test('R60 read-only: no edit controls, and the only write is a box position', async ({ page }) => {
    const stub = await stubMap(page, fixture(12))
    await openMapNotes(page)
    await expect(notes(page).first()).toBeVisible()
    await expect(page.getByTestId('knowledge-map').getByRole('button').filter({ hasText: /edit|retire|delete|approve|propose/i })).toHaveCount(0)
    await notes(page).first().click()
    // a click focuses the box (#875); "Open note" opens the side panel (#873): it has no edit controls, and neither is a write
    await page.getByTestId('focus-open').click()
    await expect(page.getByTestId('note-panel')).toBeVisible()
    await expect(page.getByTestId('note-panel').getByRole('button').filter({ hasText: /edit|retire|delete|approve|propose/i })).toHaveCount(0)
    expect(stub.calls.filter((m) => m !== 'GET')).toEqual([])
  })

  const fitted = async (page: Page) => { await page.getByTestId('map-fit').click(); await settled(page) }
  const edgeChip = (page: Page, kind: string) => page.getByTestId(`edge-chip-${kind}`)
  const linkKinds = (page: Page) => page.getByTestId('map-link').evaluateAll((els) => [...new Set(els.map((e) => e.getAttribute('data-kind')))].sort())
  const search = (page: Page) => page.getByTestId('map-search')
  /** On a phone the search is an icon in the top bar: a tap opens the field. */
  const openSearch = async (page: Page) => { if (await search(page).count() === 0) await page.getByTestId('map-search-open').click() }
  const SF = 'search-and-filters'
  const ET = 'edge-toggles'

  test('R16 search flies to a match and highlights every match', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    await search(page).fill('test')
    const items = page.getByTestId('map-search-item')
    const count = await items.count()
    expect(count).toBeGreaterThanOrEqual(2)
    await expect(page.getByTestId('map-search-count')).toContainText(`${count} match`)
    await expect(page.locator('[data-testid="map-note"][data-hit]')).toHaveCount(count)
    await expect(page.locator('[data-testid="map-note"][data-dim]')).toHaveCount(13 - count)
    await shoot(page, ['R16'], 'matches-highlighted', async () => { await fitted(page); await openSearch(page); await search(page).click() }, SF)
    const z0 = await zoomOf(page)
    await search(page).press('ArrowDown')
    await search(page).press('Enter')
    await settled(page)
    const target = page.locator('[data-testid="map-note"][data-active]')
    await expect(target).toHaveCount(1)
    await expect(target).toBeInViewport()
    expect(await zoomOf(page)).toBeGreaterThan(z0) // it flew in on the note
  })

  test('R17 search with no match says so, and Clear filters brings the notes back', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    await page.getByTestId('map-filters').click()
    await page.getByRole('checkbox', { name: 'Never opened' }).check()
    await page.keyboard.press('Escape')
    await search(page).fill('zzzqx')
    const empty = page.getByTestId('map-search-empty')
    await expect(empty).toContainText('No notes match “zzzqx”')
    await expect(empty).toContainText('Filters are on')
    await expect(page.locator('[data-testid="map-note"][data-hit]')).toHaveCount(0)
    await shoot(page, ['R17'], 'no-matches', async () => { await fitted(page); await openSearch(page); await search(page).click(); await expect(empty).toBeVisible() }, SF)
    await empty.getByRole('button', { name: 'Clear filters' }).click()
    await expect(page.getByTestId('map-filter-chips')).toHaveCount(0)
  })

  test('R18 filters by type, health and repo: chips, a count and dimmed boxes', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    await page.getByTestId('map-filters').click()
    const pop = page.getByRole('dialog', { name: 'Filters' })
    await expect(pop).toContainText('Repo')
    await pop.getByRole('checkbox', { name: 'Never opened' }).check()
    await pop.getByRole('checkbox', { name: 'Gotchas' }).check()
    await expect(page.getByTestId('map-filter-chip')).toHaveText(['Gotchas', 'never opened'])
    await page.keyboard.press('Escape')
    const text = (await page.getByTestId('map-showing-inline').textContent()) ?? ''
    const shown = Number(/Showing (\d+) of 12 notes/.exec(text)?.[1])
    expect(shown).toBeGreaterThan(0)
    expect(shown).toBeLessThan(12)
    await expect(page.locator('[data-testid="map-note"][data-dim]')).toHaveCount(13 - shown)
    await shoot(page, ['R18'], 'filters-applied', async () => { await fitted(page) }, SF)
    await page.getByRole('button', { name: 'Remove filter never opened' }).click()
    await expect(page.getByTestId('map-filter-chip')).toHaveText(['Gotchas'])
  })

  test('R21 links only: one solid grey kind, the other kinds are off', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    await fitted(page)
    await expect(edgeChip(page, 'link')).toHaveAttribute('aria-pressed', 'true')
    for (const k of ['source', 'paths', 'together']) await expect(edgeChip(page, k)).toHaveAttribute('aria-pressed', 'false')
    expect(await linkKinds(page)).toEqual(['link'])
    await edgeChip(page, 'link').click({ force: true }) // aria-disabled: Playwright would wait forever
    await expect(edgeChip(page, 'link')).toHaveAttribute('aria-pressed', 'true') // links stay on
    await shoot(page, ['R21'], 'links-only', async () => { await fitted(page) }, ET)
  })

  test('R22 used together: thicker the more steps opened both notes; R54 R64', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    await edgeChip(page, 'together').click()
    await fitted(page)
    await expect(edgeChip(page, 'together')).toHaveAttribute('aria-pressed', 'true')
    expect(await linkKinds(page)).toEqual(['link', 'together'])
    const widths = await page.locator('[data-testid="map-link"][data-kind="together"]').evaluateAll((els) => els.map((e) => ({
      weight: Number(e.getAttribute('data-weight')), width: parseFloat(getComputedStyle(e.querySelector('path')!).strokeWidth),
    })))
    const light = widths.reduce((a, b) => (b.weight < a.weight ? b : a))
    const heavy = widths.reduce((a, b) => (b.weight > a.weight ? b : a))
    expect(heavy.weight).toBeGreaterThan(light.weight)
    expect(heavy.width).toBeGreaterThan(light.width)
    await shoot(page, ['R22', 'R54', 'R64'], 'links-used-together', async () => { await fitted(page) }, ET)
  })

  test('R23 all edge kinds on: each has its own line style', async ({ page }) => {
    await stubMap(page, fixture(12))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    for (const k of ['source', 'paths', 'together']) await edgeChip(page, k).click()
    await fitted(page)
    expect(await linkKinds(page)).toEqual(['link', 'paths', 'source', 'together'])
    const dash = async (kind: string) => page.locator(`[data-testid="map-link"][data-kind="${kind}"] path`).first().evaluate((e) => { const c = getComputedStyle(e); return `${c.stroke}|${c.strokeDasharray}` })
    const styles = [await dash('link'), await dash('source'), await dash('paths'), await dash('together')]
    expect(new Set(styles).size).toBe(4) // solid grey, dashed, dotted, solid coloured
    await shoot(page, ['R23'], 'all-on', async () => { await fitted(page) }, ET)
  })

  test('R69 dark theme and a 390 px screen do not overflow', async ({ page }) => {
    await stubMap(page, fixture(299))
    await page.emulateMedia({ colorScheme: 'dark' })
    await page.setViewportSize({ width: 390, height: 780 })
    await openMapNotes(page)
    await expect(page.locator('html')).toHaveClass(/dark/)
    await expect(notes(page).first()).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
    await expect(page.getByRole('button', { name: 'Fit to screen' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Fit to screen' })).toBeInViewport()
  })

  test('R8 map, one repo, all healthy: no health counts', async ({ page }) => {
    await stubMap(page, flagged(12, {}))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    await expect(page.getByTestId('health-ok')).toContainText('All 12 notes healthy')
    await expect(page.locator('[data-testid^="health-"][aria-pressed]')).toHaveCount(0)
    await shoot(page, ['R8'], 'all-healthy', () => refit(page))
  })

  test('R11 health strip, all healthy', async ({ page }) => {
    await stubMap(page, flagged(12, {}))
    await openMapNotes(page)
    const strip = page.getByTestId('health-strip')
    await expect(strip).toContainText('acme/app')
    await expect(page.getByTestId('health-ok')).toContainText('All 12 notes healthy')
    await expect(strip.getByRole('button')).toHaveCount(0)
    await shoot(page, ['R11'], 'all-healthy', async () => { await expect(strip).toBeVisible() }, STRIP)
  })

  test('R9 health strip: counts shown', async ({ page }) => {
    await stubMap(page, flagged(12, MIXED))
    await openMapNotes(page)
    await expect(page.getByTestId('health-stale')).toContainText('2 stale')
    await expect(page.getByTestId('health-pending')).toContainText('2 pending')
    await expect(page.getByTestId('health-broken')).toContainText('1 broken')
    await expect(page.getByTestId('health-never')).toContainText('2 never opened')
    await expect(page.getByTestId('health-new')).toContainText('2 new')
    await expect(page.getByTestId('health-ok')).toHaveCount(0)
    await shoot(page, ['R9'], 'counts-shown', () => refit(page), STRIP)
  })

  test('R10 health strip: a count filters the map, the chip removes the filter', async ({ page }) => {
    await stubMap(page, flagged(12, MIXED))
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    const stale = page.getByTestId('health-stale')
    await stale.click()
    await expect(stale).toHaveAttribute('aria-pressed', 'true')
    await expect(page.locator('[data-testid="map-note"][data-dimmed="true"]')).toHaveCount(11) // 13 boxes, 2 stale (the hub has no flag, so it dims too)
    await expect(page.locator('[data-testid="map-note"][data-health~="stale"]:not([data-dimmed])')).toHaveCount(2)
    await page.getByTestId('health-pending').click() // any of the chosen
    await expect(page.locator('[data-testid="map-note"][data-dimmed="true"]')).toHaveCount(9)
    await expect(page.getByText('any of these')).toBeVisible()
    await page.getByTestId('health-pending').click()
    await shoot(page, ['R10'], 'filter-active', () => refit(page), STRIP)
    await stale.click() // the chip with the x removes it
    await expect(stale).toHaveAttribute('aria-pressed', 'false')
    await expect(page.locator('[data-testid="map-note"][data-dimmed="true"]')).toHaveCount(0)
  })

  const MARKS = [
    { r: 'R37', state: 'stale', flags: { 1: ['stale'] }, check: async (box: Locator) => { await expect(box.getByTestId('map-dot')).toHaveAttribute('data-dot', 'stale') } },
    { r: 'R38', state: 'pending', flags: { 1: ['pending'] }, check: async (box: Locator) => { await expect(box).toHaveCSS('border-top-style', 'dashed') } },
    { r: 'R39', state: 'broken-link', flags: { 1: ['broken'] }, check: async (box: Locator) => { await expect(box.getByTestId('map-dot')).toHaveAttribute('data-dot', 'broken') } },
    { r: 'R40', state: 'never-opened', flags: { 1: ['never'] }, check: async (box: Locator) => { await expect(box).toHaveCSS('opacity', '0.55') } },
    { r: 'R41', state: 'new', flags: { 1: ['new'] }, check: async (box: Locator) => { await expect(box.getByTestId('map-new-badge')).toHaveText('New') } },
  ] as const
  for (const m of MARKS) {
    test(`${m.r} note health on a box: ${m.state}`, async ({ page }) => {
      await stubMap(page, flagged(12, m.flags))
      await openMapNotes(page)
      const box = page.locator('[data-testid="map-note"][data-health]:not([data-health=""])')
      await expect(box).toHaveCount(1)
      await m.check(box)
      await expect(box).toHaveAttribute('aria-label', /Stale|Pending|Broken|Never|New/)
      await shoot(page, [m.r], m.state, async () => { await refit(page); await expect(box).toBeVisible() }, BOXES)
    })
  }

  test('R65 the opening view is the plain map plus a small health strip; a count applies a filter', async ({ page }) => {
    await stubMap(page, flagged(12, MIXED))
    await page.setViewportSize({ width: 360, height: 780 })
    await openMapNotes(page)
    await expect(notes(page)).toHaveCount(13)
    await expect(page.locator('[data-testid="map-note"][data-dimmed="true"]')).toHaveCount(0) // nothing is filtered at first
    await expect(page.getByTestId('health-strip')).toBeVisible()
    expect(await noHorizontalScroll(page)).toBe(true)
    await page.getByTestId('health-broken').click()
    await expect(page.locator('[data-testid="map-note"][data-dimmed="true"]').first()).toBeAttached() // only the boxes on screen are in the page
    await expect(page.locator('[data-testid="map-note"][data-health~="broken"]')).not.toHaveAttribute('data-dimmed', 'true')
    expect(await noHorizontalScroll(page)).toBe(true)
  })
  test.describe('focus mode, whole brain and the phone layout', () => {
    const FOCUS = 'focus-mode'
    const WHOLE = 'whole-brain'
    const PHONE = 'phone'
    const box = (page: Page, id: string) => page.locator(`[data-testid="map-note"][data-id="${id}"]`)
    const target = `repos/${REPO}/conventions/n006`
    const kindsOf = (page: Page) => page.getByTestId('map-link').evaluateAll((els) => [...new Set(els.map((e) => e.getAttribute('data-kind')))].sort())
    const refitAll = async (page: Page) => { await page.getByTestId('map-fit').click(); await settled(page) }
    const wholeSwitch = async (page: Page) => {
      if (page.viewportSize()!.width < 768) await page.getByTestId('map-filters').click()
      await page.getByRole('switch', { name: 'Whole brain' }).click({ timeout: 4000 })
      await page.keyboard.press('Escape')
    }
    /** Back to the plain map, then focus `id` again, so a resize does not leave the view on the wrong place. */
    const refocus = async (page: Page, id: string) => {
      await page.keyboard.press('Escape')
      await expect(page.locator('[data-focus]')).toHaveCount(0)
      await refitAll(page)
      await box(page, id).click()
      await expect(box(page, id)).toHaveAttribute('data-focus', 'self')
      await settled(page)
    }

    test('R19 focus mode, 1 hop: others dim, every edge kind shows for the note, the breadcrumb goes back; R64', async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 860 })
      await stubMap(page, fixture(12))
      await openMapNotes(page)
      await expect(notes(page)).toHaveCount(13)
      expect(await kindsOf(page)).toEqual(['link']) // the toggles are off
      await box(page, target).click()
      await expect(box(page, target)).toHaveAttribute('data-focus', 'self')
      await expect(page.getByTestId('focus-bar')).toContainText('Conventions')
      await expect(page.getByTestId('focus-bar')).toContainText('Map')
      expect(await page.locator('[data-testid="map-note"][data-focus="near"]').count()).toBeGreaterThanOrEqual(2)
      expect(await page.locator('[data-testid="map-note"][data-dimmed="true"]').count()).toBeGreaterThan(0)
      // every kind the note has shows, though Same run, Same code paths and Used together are off
      const kinds = await kindsOf(page)
      expect(kinds).toContain('link')
      expect(kinds).toContain('source')
      expect(kinds).toContain('paths')
      await expect(page.getByTestId('edge-chip-source')).toHaveAttribute('aria-pressed', 'false')
      await shoot(page, ['R19', 'R64'], '1-hop', () => refocus(page, target), FOCUS)
      await page.setViewportSize({ width: 1280, height: 860 })
      await page.getByTestId('focus-back').click()
      await expect(page.getByTestId('focus-bar')).toHaveCount(0)
      await expect(page.locator('[data-focus]')).toHaveCount(0)
      expect(await kindsOf(page)).toEqual(['link'])
    })

    test('R20 focus mode, 2 hops: the neighbours of the neighbours light up', async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 860 })
      await stubMap(page, fixture(12))
      await openMapNotes(page)
      await box(page, target).click()
      const one = await page.locator('[data-testid="map-note"][data-focus]').count()
      await page.getByTestId('focus-hops-2').click()
      await expect(page.getByTestId('focus-hops-2')).toHaveAttribute('aria-checked', 'true')
      await expect.poll(() => page.locator('[data-testid="map-note"][data-focus]').count()).toBeGreaterThan(one)
      await shoot(page, ['R20'], '2-hops', async () => { await refocus(page, target); await page.getByTestId('focus-hops-2').click().catch(() => undefined) }, FOCUS)
      await page.setViewportSize({ width: 1280, height: 860 })
      await page.keyboard.press('Escape')
      await expect(page.getByTestId('focus-bar')).toHaveCount(0)
    })

    test('R13 R61 whole brain: Shared topics in the middle, a circle per repo, and the choice sits in the URL', async ({ page }) => {
      const whole = wholeFixture([{ name: 'acme/app', count: 12 }, { name: 'acme/web', count: 8 }, { name: 'acme/api', count: 6 }])
      await page.setViewportSize({ width: 1280, height: 860 })
      await stubMap(page, fixture(12), 'ok', whole)
      await openMap(page)
      await expect(bubbles(page)).toHaveCount(6)
      await wholeSwitch(page)
      await expect(page).toHaveURL(/scope=whole/)
      await expect(bubbles(page)).toHaveCount(4) // three repos and the shared topics in the middle
      await expect(notes(page)).toHaveCount(0)
      await expect(page.locator('[data-testid="map-bubble"][data-kind="repo"]', { hasText: 'Shared topics' })).toBeVisible()
      for (const r of ['acme/app', 'acme/web', 'acme/api']) await expect(page.locator('[data-testid="map-bubble"][data-repo="' + r + '"]')).toBeVisible()
      await expect(page.getByTestId('map-hint')).toHaveText('Tap a repo to open its clusters')
      await expect(zoomLabel(page)).toHaveText('Clusters')
      await expect(page.getByTestId('health-strip')).toContainText('Whole brain')
      await shoot(page, ['R13', 'R61'], 'several-repos', async () => { await showCanvas(page); await refitAll(page) }, WHOLE)
      await page.setViewportSize({ width: 1280, height: 860 })
      // a click on a repo opens its clusters, and "Whole brain" goes back
      await page.locator('[data-testid="map-bubble"][data-repo="acme/web"]').click()
      await expect(clusterBubbles(page).first()).toBeVisible()
      await expect(page.getByTestId('map-scope')).toHaveText('acme/web')
      await expect(page.getByTestId('map-hint')).toContainText('Tap a cluster')
      await page.getByTestId('map-back-whole').click()
      await expect(page.locator('[data-testid="map-bubble"][data-repo="acme/web"]')).toBeVisible()
      await page.getByRole('switch', { name: 'Whole brain' }).click() // and back to the one repo
      await expect(page).not.toHaveURL(/scope=whole/)
      await expect(bubbles(page)).toHaveCount(6)
    })

    test('whole brain: a repo opens its clusters, a cluster its boxes, in the labelled repo block', async ({ page }) => {
      const whole = wholeFixture([{ name: 'acme/app', count: 12 }, { name: 'acme/web', count: 8 }])
      await page.setViewportSize({ width: 1280, height: 860 })
      await stubMap(page, fixture(12), 'ok', whole)
      await openMap(page)
      await wholeSwitch(page)
      await page.locator('[data-testid="map-bubble"][data-repo="acme/web"]').click()
      await clusterBubbles(page).first().click()
      await expect(notes(page).first()).toBeVisible()
      await expect(zoomLabel(page)).toHaveText(/^\d+%$/)
      await refitAll(page)
      await expect(page.locator('[data-testid="map-cluster"][data-level="repo"]', { hasText: 'acme/web' })).toBeVisible()
    })

    test('R14 whole brain: a repo with few notes is a small circle', async ({ page }) => {
      const whole = wholeFixture([{ name: 'acme/app', count: 24 }, { name: 'acme/tiny', count: 1 }])
      await stubMap(page, fixture(12), 'ok', whole)
      await openMap(page)
      await wholeSwitch(page)
      const tiny = page.locator('[data-testid="map-bubble"][data-repo="acme/tiny"]')
      await expect(tiny).toBeAttached()
      await expect(tiny).toContainText('1') // its one note (the hub is not counted)
      await shoot(page, ['R14'], 'a-repo-with-few-notes', async () => { await showCanvas(page); await refitAll(page) }, WHOLE)
    })

    test('R15 whole brain: a repo with 300 notes is one circle that says how many clusters it holds', async ({ page }) => {
      const whole = wholeFixture([{ name: 'acme/app', count: 299 }, { name: 'acme/web', count: 9 }, { name: 'acme/api', count: 4 }])
      await stubMap(page, fixture(12), 'ok', whole)
      await openMap(page)
      await wholeSwitch(page)
      const big = page.locator('[data-testid="map-bubble"][data-repo="acme/app"]')
      await expect(big).toContainText('240') // its topics are in the shared circle
      await expect(big).toContainText('4 clusters')
      expect(await bubbles(page).count()).toBeLessThanOrEqual(4)
      expect(await notes(page).count()).toBe(0)
      await shoot(page, ['R15'], 'a-repo-with-300-notes', async () => { await showCanvas(page); await refitAll(page) }, WHOLE)
      expect(await noHorizontalScroll(page)).toBe(true)
    })

    test.describe('on a phone', () => {
      test.use({ hasTouch: true })
      const phone = async (page: Page, whole = false) => {
        await page.setViewportSize({ width: 360, height: 780 })
        await stubMap(page, fixture(12), 'ok', whole ? wholeFixture([{ name: 'acme/app', count: 12 }, { name: 'acme/web', count: 5 }]) : undefined)
        await openMapNotes(page)
        await expect(notes(page)).toHaveCount(13)
      }

      test('R42 the map: pinch zooms, a drag pans, the page does not scroll sideways', async ({ page }) => {
        await phone(page)
        const view = () => page.locator('.react-flow__viewport').evaluate((el) => { const m = new DOMMatrix(getComputedStyle(el).transform); return { z: m.a, x: m.e, y: m.f } })
        await refitAll(page)
        const before = await view()
        const at = (await page.locator('.react-flow__pane').boundingBox())!
        await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2)
        await page.keyboard.down('Control') // a pinch reaches the page as a wheel with ctrl
        await page.mouse.wheel(0, -400)
        await page.keyboard.up('Control')
        await expect.poll(async () => (await view()).z).toBeGreaterThan(before.z)
        const zoomed = await view()
        await page.mouse.move(at.x + 8, at.y + at.height - 100) // the top-left and the bottom row (Legend, zoom) are panels
        await page.mouse.down()
        await page.mouse.move(at.x + 108, at.y + at.height - 160, { steps: 6 })
        await page.mouse.up()
        await expect.poll(async () => (await view()).x).not.toBe(zoomed.x)
        await expect(page.locator('.react-flow')).toHaveCSS('touch-action', 'none')
        expect(await noHorizontalScroll(page)).toBe(true)
        await shoot(page, ['R42'], 'map', async () => { await refitAll(page) }, PHONE)
      })

      test('R43 a tap on a box opens the bottom sheet; Esc closes it and ends focus', async ({ page }) => {
        await phone(page)
        await refitAll(page)
        await expect(page.getByTestId('note-sheet')).toHaveCount(0)
        const b = (await box(page, target).boundingBox())!
        await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2)
        const sheet = page.getByTestId('note-sheet')
        await expect(sheet).toBeVisible()
        await expect(sheet).toContainText('Links to')
        await expect(sheet.getByTestId('focus-hops-1')).toBeVisible()
        await expect(page.getByTestId('focus-bar')).toHaveCount(0) // the desktop bar is not on a phone
        expect(await page.locator('[data-testid="map-note"][data-dimmed="true"]').count()).toBeGreaterThan(0)
        await shoot(page, ['R43'], 'bottom-sheet', async () => { await page.keyboard.press('Escape'); await refitAll(page); const r = (await box(page, target).boundingBox())!; await page.touchscreen.tap(r.x + r.width / 2, r.y + r.height / 2); if (page.viewportSize()!.width < 768) await expect(sheet).toBeVisible(); else await expect(page.getByTestId('focus-bar')).toBeVisible() }, PHONE)
        await page.setViewportSize({ width: 360, height: 780 })
        await page.keyboard.press('Escape')
        await expect(sheet).toHaveCount(0)
        await expect(page.locator('[data-focus]')).toHaveCount(0)
      })

      test('R44 the top bar: back, search, filters and edges share one row, nothing scrolls sideways', async ({ page }) => {
        await phone(page)
        const [s, f, e] = await Promise.all(['map-search-open', 'map-filters', 'map-edges-menu'].map((t) => page.getByTestId(t).boundingBox()))
        expect(Math.abs(s!.y - f!.y)).toBeLessThan(12)
        expect(Math.abs(s!.y - e!.y)).toBeLessThan(12)
        expect(f!.height).toBeGreaterThanOrEqual(44)
        expect(await noHorizontalScroll(page)).toBe(true)
        await shoot(page, ['R44'], 'top-bar-with-search-and-filters', async () => { await expect(page.getByTestId(page.viewportSize()!.width < 768 ? 'map-search-open' : 'map-search')).toBeVisible() }, PHONE)
      })

      test('R45 the edges menu: a switch turns a kind on, its lines appear', async ({ page }) => {
        await phone(page)
        expect(await kindsOf(page)).toEqual(['link'])
        await page.getByTestId('map-edges-menu').click()
        await page.getByRole('switch', { name: 'Used together' }).click()
        await expect(page.getByRole('switch', { name: 'Used together' })).toHaveAttribute('aria-checked', 'true')
        await expect.poll(() => kindsOf(page)).toContain('together')
        await shoot(page, ['R45'], 'edges-menu', async () => { await page.keyboard.press('Escape'); if (page.viewportSize()!.width >= 768) return; await page.getByTestId('map-edges-menu').click(); await expect(page.getByRole('switch', { name: 'Used together' })).toBeVisible() }, PHONE)
      })

      test('R12 the health chip row sits under the top bar and scrolls on its own', async ({ page }) => {
        await page.setViewportSize({ width: 360, height: 780 })
        await stubMap(page, flagged(12, MIXED))
        await openMapNotes(page)
        const strip = page.getByTestId('health-strip')
        await expect(strip).toBeVisible()
        const [bar, row] = await Promise.all([page.getByTestId('map-toolbar').boundingBox(), strip.boundingBox()])
        expect(row!.y).toBeGreaterThan(bar!.y + bar!.height - 1) // under the top bar
        expect(await strip.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true) // more chips than fit
        await strip.evaluate((el) => { el.scrollLeft = 80 })
        expect(await strip.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0)
        expect(await noHorizontalScroll(page)).toBe(true) // the row scrolls, the page does not
        await shoot(page, ['R12'], 'phone', async () => { await strip.evaluate((el) => { el.scrollLeft = 0 }) }, 'health-summary-strip')
      })

      test('whole brain on a phone: the switch sits in the Filters popover', async ({ page }) => {
        await phone(page, true)
        await wholeSwitch(page)
        await expect(bubbles(page)).toHaveCount(3) // two repos and the shared topics
        expect(await noHorizontalScroll(page)).toBe(true)
      })
    })
  })
})
