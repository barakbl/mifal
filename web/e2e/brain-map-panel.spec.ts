// The Brain Map side panel (#873, design 867): a right slide-in on desktop, a bottom sheet on a phone, with the tabs
// Overview, Usage, History and Links, the rendered note text, loading, re-check queued and note-not-found states.
// The map and note APIs answer from stubs; the server side is covered by server/tests/test_brain_note.py.
// Screenshots (360 and desktop, light and dark) go to $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import fs from 'node:fs'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

const SHOTS = process.env.MIFAL_SPEC_SHOTS_DIR || 'test-results/spec-shots'
const VIEWPORTS = [{ name: '360', width: 360, height: 780 }, { name: 'desktop', width: 1280, height: 860 }] as const
const THEMES = ['light', 'dark'] as const
const REPO = 'acme/app'
const SCREEN = 'side-panel'
const ID = `repos/${REPO}/gotchas/uv-sync`
const OTHER = `repos/${REPO}/conventions/schemas`
const GONE = `repos/${REPO}/gotchas/retired-note`

const note = (id: string, cluster: string, title: string, over: Record<string, unknown> = {}) => ({
  id, path: `${id}.md`, title, type: cluster, kind: 'convention', cluster, is_hub: cluster === 'hub', is_topic: false, repos: [REPO], sources: ['run-212', 'run-240'],
  verified: '2026-11-20', updated: '2026-11-20', last_confirmed: '2026-12-01', confirmed_commit: 'a1b2c3d', recheck_pending: false, team: false, summary: 'Run uv sync before the tests, or the lockfile is stale.',
  backlinks: 2, stale: false, shown: 14, inlined: 2, opened: 9, cited: 4, last_used: '2026-12-10T10:00:00Z', orphan: false, obsidian_url: `obsidian://open?path=${encodeURIComponent(`${id}.md`)}`, ...over,
})
const MAP = {
  repo: REPO,
  notes: [note(`repos/${REPO}/_hub`, 'hub', `Hub: how to work in ${REPO}`), note(ID, 'gotcha', 'uv sync needs the lockfile'), note(OTHER, 'convention', 'New schemas go in their own module')],
  links: [{ src: `repos/${REPO}/_hub`, dst: ID, broken: false }, { src: ID, dst: OTHER, broken: false }, { src: ID, dst: '?nowhere', broken: true }],
  positions: {},
}
const DIFF = 'diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1,2 +1,3 @@\n # uv sync needs the lockfile\n-Run uv sync.\n+Run uv sync --locked before the tests.\n+It fails when uv.lock is stale.'
const DETAIL = {
  note: MAP.notes[1],
  body_md: '# uv sync needs the lockfile\n\nRun `uv sync --locked` before the tests. See [[conventions/schemas]].\n\n## Why\n\n- the lockfile drifts\n- CI fails on a stale `uv.lock`\n\n```\ncd server && uv sync --locked\n```\n\n**Evidence:** server/pyproject.toml',
  why: 'Three runs failed on a fresh checkout because the environment was not synced.', solves: 'Anyone running the server tests gets the right packages first time.', trigger: 'failure',
  evidence: ['server/pyproject.toml: dependencies', 'server/uv.lock'], runs: 3, paths: ['server/pyproject.toml', 'server/uv.lock'], pending: null,
  uses: [
    { ticket: '812', run: '1', step: '04-coder', role: 'coder', how: 'opened', at: '2026-12-10T10:00:00Z' },
    { ticket: '812', run: '1', step: '06-reviewer', role: 'reviewer', how: 'cited', at: '2026-12-10T11:00:00Z' },
    { ticket: '790', run: '2', step: '03-planner', role: 'planner', how: 'shown', at: '2026-12-02T09:00:00Z' },
  ],
  history: [
    { commit: 'a1b2c3d', date: '2026-12-01T09:00:00Z', msg: 'Re-check: confirmed against main', diff: DIFF },
    { commit: '9f8e7d6', date: '2026-11-20T09:00:00Z', msg: 'Add uv sync note', diff: '@@ -0,0 +1 @@\n+# uv sync needs the lockfile' },
  ],
  log: ['- 2026-11-20 added [[gotchas/uv-sync]] from run-212', '- 2026-12-01 confirmed [[gotchas/uv-sync]] against a1b2c3d'],
  rechecks: [{ date: '2026-12-01T09:00:00Z', result: 'confirmed', reason: 'paths', commit: 'a1b2c3d' }],
  links_out: [{ src: ID, dst: OTHER, broken: false }, { src: ID, dst: '?nowhere', broken: true }],
  links_in: [{ src: `repos/${REPO}/_hub`, dst: ID, broken: false }], broken: ['?nowhere'],
  together: [{ id: OTHER, title: 'New schemas go in their own module', weight: 4, label: '4 steps' }],
  same_source: [{ id: `repos/${REPO}/_hub`, title: MAP.notes[0].title, weight: 1, label: 'run-212' }], same_paths: [],
}

async function stub(page: Page, mode: 'ok' | 'hold' | 'gone' = 'ok') {
  const calls: string[] = []
  let queued = false
  let release: () => void = () => undefined
  const held = new Promise<void>((r) => { release = r })
  await page.route('**/brain/map', (route) => route.fulfill({ json: MAP }))
  await page.route('**/brain/map/positions', (route) => { calls.push(route.request().method()); return route.fulfill({ json: {} }) })
  await page.route('**/brain/notes/**', async (route) => {
    const req = route.request()
    calls.push(`${req.method()} ${new URL(req.url()).pathname.replace(/^.*\/brain\//, '')}`)
    if (req.method() === 'POST') { queued = true; return route.fulfill({ status: 202, json: { queued: true, position: 2 } }) }
    if (mode === 'hold') await held
    if (mode === 'gone' || req.url().endsWith(GONE)) return route.fulfill({ status: 404, json: { detail: `${GONE} is not in the vault`, code: 'not_found' } })
    return route.fulfill({ json: { ...DETAIL, note: { ...DETAIL.note, recheck_pending: queued } } })
  })
  return { calls, release }
}

const open = (page: Page, id = ID) => page.goto(rp(`/knowledge?view=map&note=${encodeURIComponent(id)}`))
const panel = (page: Page) => page.getByTestId('note-panel')

function record(shot: { requirement: string; screen: string; state: string; viewport: string; theme: string; file: string }) {
  const index = path.join(SHOTS, 'index.json')
  const cur = fs.existsSync(index) ? (JSON.parse(fs.readFileSync(index, 'utf8')) as { shots: (typeof shot)[] }) : { shots: [] }
  cur.shots = [...cur.shots.filter((s) => s.file !== shot.file || s.requirement !== shot.requirement), shot]
  fs.writeFileSync(index, JSON.stringify(cur, null, 1))
}

async function shoot(page: Page, requirement: string, state: string, ready: () => Promise<void>) {
  for (const v of VIEWPORTS) {
    for (const theme of THEMES) {
      await page.setViewportSize({ width: v.width, height: v.height })
      await page.emulateMedia({ colorScheme: theme })
      await page.evaluate((t) => { document.documentElement.classList.toggle('dark', t === 'dark') }, theme)
      await ready()
      await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
      const file = `${SCREEN}--${state}/${v.name}-${theme}.png`
      fs.mkdirSync(path.dirname(path.join(SHOTS, file)), { recursive: true })
      await page.screenshot({ path: path.join(SHOTS, file) })
      record({ requirement, screen: SCREEN, state, viewport: v.name, theme, file })
    }
  }
}

const tab = (page: Page, name: string) => async () => {
  await expect(panel(page)).toBeVisible()
  await panel(page).getByRole('tab', { name: new RegExp(name, 'i') }).click()
  await expect(panel(page).getByTestId(`note-${name.toLowerCase()}`)).toBeVisible()
}

test.describe('brain map side panel', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R24 Overview: type, why, solves, dates, sources, evidence, code paths', async ({ page }) => {
    await stub(page)
    await open(page)
    const p = panel(page)
    await expect(p.getByTestId('note-overview')).toContainText('Three runs failed on a fresh checkout')
    await expect(p.getByTestId('note-sources')).toContainText('run-212')
    await expect(p).toContainText('server/uv.lock')
    await expect(p.getByRole('link', { name: /open in obsidian/i })).toHaveAttribute('href', /^obsidian:\/\//)
    await expect(p.getByRole('button', { name: /re-check now/i })).toBeEnabled()
    await shoot(page, 'R24', 'overview', async () => { await expect(p.getByTestId('note-overview')).toBeVisible() })
  })

  test('R25 Usage: counts, last used, ticket, run, step, role', async ({ page }) => {
    await stub(page)
    await open(page)
    await tab(page, 'Usage')()
    await expect(panel(page).getByTestId('note-usage')).toContainText('06-reviewer')
    await expect(panel(page).getByTestId('note-usage')).toContainText('#812')
    await shoot(page, 'R25', 'usage', tab(page, 'Usage'))
  })

  test('R26 History: git versions with diffs, log lines and re-check results', async ({ page }) => {
    await stub(page)
    await open(page)
    await tab(page, 'History')()
    const h = panel(page).getByTestId('note-history')
    await expect(h).toContainText('a1b2c3d')
    await expect(h).toContainText('against a1b2c3d')
    await expect(h.getByText('+Run uv sync --locked before the tests.')).toBeVisible()
    await shoot(page, 'R26', 'history', tab(page, 'History'))
  })

  test('R27 Links: in, out, broken and related; a row opens that note', async ({ page }) => {
    await stub(page)
    await open(page)
    await tab(page, 'Links')()
    const l = panel(page).getByTestId('note-links')
    await expect(l).toContainText('Broken or ambiguous')
    await expect(l).toContainText('4× together')
    await shoot(page, 'R27', 'links', tab(page, 'Links'))
    await l.getByRole('button', { name: /New schemas go in/ }).first().click()
    await expect(page).toHaveURL(new RegExp(encodeURIComponent(OTHER).replace(/%2F/g, '%2F')))
  })

  test('R28 the full note text is rendered, and Back returns to the Overview', async ({ page }) => {
    await stub(page)
    await open(page)
    await panel(page).getByRole('button', { name: /read the full note/i }).click()
    const full = panel(page).getByTestId('note-full-text')
    await expect(full.locator('code').first()).toBeVisible() // markdown, not raw backticks
    await expect(full).not.toContainText('`')
    await shoot(page, 'R28', 'full-note-text', async () => {
      if (!(await full.isVisible())) await panel(page).getByRole('button', { name: /read the full note/i }).click()
      await expect(full).toBeVisible()
    })
    await full.getByRole('button', { name: /back to overview/i }).click()
    await expect(panel(page).getByTestId('note-overview')).toBeVisible()
  })

  test('R29 loading', async ({ page }) => {
    const s = await stub(page, 'hold')
    await open(page)
    await expect(panel(page).getByTestId('note-loading')).toBeVisible()
    await shoot(page, 'R29', 'loading', async () => { await expect(panel(page).getByTestId('note-loading')).toBeVisible() })
    s.release()
    await expect(panel(page).getByTestId('note-overview')).toBeVisible()
  })

  test('R30 Re-check now queues the note and says so', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await panel(page).getByRole('button', { name: /re-check now/i }).click()
    await expect(panel(page).getByRole('button', { name: /re-check queued/i })).toBeDisabled()
    await expect(panel(page).getByTestId('note-recheck-banner')).toContainText('2nd in the librarian queue')
    expect(s.calls.filter((c) => c.startsWith('POST'))).toEqual([`POST notes/${ID}/recheck`])
    await shoot(page, 'R30', 're-check-queued', async () => { await expect(panel(page).getByTestId('note-recheck-banner')).toBeVisible() })
  })

  test('R31 a note that is not in the vault', async ({ page }) => {
    await stub(page)
    await open(page, GONE)
    const nf = panel(page).getByTestId('note-not-found')
    await expect(nf).toContainText('This note is not in the vault anymore')
    await expect(nf).toContainText(GONE)
    await shoot(page, 'R31', 'note-not-found', async () => { await expect(nf).toBeVisible() })
    await nf.getByRole('button', { name: /back to the map/i }).click()
    await expect(panel(page)).toHaveCount(0)
    await expect(page).not.toHaveURL(/note=/)
  })

  test('R66 a right slide-in on desktop, a bottom sheet on a phone', async ({ page }) => {
    await stub(page)
    await page.setViewportSize({ width: 1280, height: 860 })
    await open(page)
    await expect(panel(page).getByTestId('note-overview')).toBeVisible()
    await expect(panel(page)).toHaveAttribute('data-side', 'right')
    await expect.poll(async () => (await panel(page).boundingBox())?.x ?? 0).toBeGreaterThan(1280 - 600 - 1) // settled in (the slide animates)
    let box = (await panel(page).boundingBox())!
    expect(Math.round(box.x + box.width)).toBe(1280)
    expect(Math.round(box.height)).toBe(860)
    expect(box.width).toBeLessThan(700)
    expect(await noHorizontalScroll(page)).toBe(true)

    await page.setViewportSize({ width: 360, height: 780 })
    await expect(panel(page)).toHaveAttribute('data-side', 'bottom')
    await expect.poll(async () => { const b = await panel(page).boundingBox(); return b ? Math.round(b.y + b.height) : 0 }).toBe(780)
    box = (await panel(page).boundingBox())!
    expect(Math.round(box.width)).toBe(360)
    expect(Math.round(box.x)).toBe(0)
    expect(box.height).toBeLessThan(780)
    expect(await noHorizontalScroll(page)).toBe(true)
  })

  test('R60 the panel is read-only: the only writes are the re-check and Ask', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await expect(panel(page).getByTestId('note-overview')).toBeVisible()
    for (const name of ['Usage', 'History', 'Links']) {
      await panel(page).getByRole('tab', { name: new RegExp(name, 'i') }).click()
      await expect(panel(page).getByRole('button').filter({ hasText: /edit|retire|delete|approve|propose/i })).toHaveCount(0)
    }
    expect(s.calls.filter((c) => !c.startsWith('GET'))).toEqual([])
  })
})
