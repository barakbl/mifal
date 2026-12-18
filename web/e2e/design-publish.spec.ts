// Publishing a demo version (docs/design-studio.md, "Published demos"). Two things:
//  1. the package of a version, zipped by mifal's own code and opened from disk (file://) in Chromium: the demo runs under the CSP and the
//     review bar shows;
//  2. the Refine step on the fake backend's own studio data (issue 62): Publish, a real Download ZIP, the published state after a fake
//     publish (only the site publish and the repo's publish settings are faked: no GitHub Pages in e2e), and Unpublish. Nothing here waits on a timer: every step awaits what it shows.
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { expect, test } from '@playwright/test'
import { addFakeIssue, api, createWorkflow, noHorizontalScroll, rp, setActive } from './helpers'

const ISSUE = 62 // belongs to this spec (see global-setup.ts)
const BRIEF = '# Widget list\n<!-- has-ui: true -->\n\n## Goals\n- Find a widget fast\n\n## Screens\n- **Main screen**: the list\n  - Empty\n  - Error\n'

test.describe('design publish', () => {
  test.skip(({ isMobile }) => isMobile, 'one run on the desktop project; the dialog is checked at 360 px inside it')

  test('a ZIP opened from disk runs the demo and the review bar in Chromium', async ({ page }) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mifal-demo-zip-'))
    const zip = path.join(dir, 'demo.zip')
    execFileSync('uv', ['run', '--project', '../server', 'python', path.resolve('e2e/fixtures/build-demo-package.py'), zip, '1'], { stdio: 'pipe' })
    const out = path.join(dir, 'unzipped')
    fs.mkdirSync(out)
    execFileSync('unzip', ['-q', zip, '-d', out])
    const errors: string[] = []
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
    page.on('pageerror', (e) => errors.push(String(e)))
    await page.goto(`file://${out}/index.html`)
    await expect(page.locator('#out')).toContainText('kit function') // kit.js and icons.js, vendored, ran
    await expect(page.locator('#out svg')).toHaveCount(1)
    await expect(page.locator('#title')).toHaveCSS('color', 'rgb(1, 2, 3)')
    await expect(page.locator('#mifal-review-bar')).toHaveText('review bar for 1094-fixture')
    expect(await page.evaluate(() => (window as unknown as { mifalDemo: { option: string; version: number } }).mifalDemo)).toMatchObject({ option: 'a', version: 3 })
    expect(await page.locator('meta[http-equiv="Content-Security-Policy"]').count()).toBe(1)
    expect(errors).toEqual([])
  })

  test('Refine on the fake backend: Publish, a real Download ZIP, the published state after a fake publish, Unpublish', async ({ page, request }) => {
    test.setTimeout(240_000)
    addFakeIssue(ISSUE, 'Design the widget list', ['enhancement'])
    const wf = await createWorkflow(request, 'template', 'design', 'alpha', 'design')
    await setActive(request, wf, 1)
    await expect.poll(async () => (await request.post(`${api()}/issues/${ISSUE}/move`, { data: { to: 'ready', workflow: wf } })).status(), { timeout: 30_000 }).toBeLessThan(300)
    await expect.poll(async () => {
      const res = await request.get(`${api()}/issues/${ISSUE}/design`)
      return res.ok() ? ((await res.json()) as { status: string }).status : res.status()
    }, { timeout: 60_000 }).toBe('waiting')
    const approved = await request.post(`${api()}/issues/${ISSUE}/design/brief/approve`, { data: { markdown: BRIEF, has_ui: true } })
    expect(approved.status(), await approved.text()).toBeLessThan(300)

    // The studio data is the fake backend's own: a real brief, a real built version, a real package. Only what needs GitHub Pages is
    // faked: the repo's publish settings (the e2e repo has no public/ folder on main) and the site publish and its states.
    let published: Record<string, unknown>[] = []
    const posts: { option: string; version: string; mode: string }[] = []
    const deletes: string[] = []
    let goLive = false // the test lets the fake publish finish, after it has seen it publishing
    await page.route(/\/api\/repos\/alpha\/publish\/settings$/, (route) => route.fulfill({
      json: { settings: { mode: 'site', dir: 'public', base_url: 'https://x.github.io/r/' }, effective_mode: 'site', reason: null },
    }))
    await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design/(publish|published.*)$`), async (route) => {
      const method = route.request().method()
      const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
      if (p === '/publish' && method === 'POST') {
        const body = route.request().postDataJSON() as { option: string; version: string; mode: string }
        posts.push(body)
        if (body.mode === 'zip') return route.fallback() // the real package, zipped by the real server
        const n = body.version.replace(/^v/, '') // the API lists and targets the number
        const url = `https://x.github.io/r/demos/${ISSUE}-widget/${body.option}/${n}/`
        published = [{ option: body.option, version: n, url, state: 'publishing', publish_id: 'p1', error: null, removing: false }]
        return route.fulfill({ status: 201, json: { id: 'p1', issue: 3000, target: `demos/${ISSUE}-widget/${body.option}/${n}`, url } })
      }
      if (p === '/published' && method === 'GET') {
        if (published.length && published[0].state === 'publishing' && goLive) published = [{ ...published[0], state: 'live' }]
        return route.fulfill({ json: { published, folder_url: `https://x.github.io/r/demos/${ISSUE}-widget/` } })
      }
      if (p.startsWith('/published/') && method === 'DELETE') {
        deletes.push(p)
        published = published.map((x) => ({ ...x, removing: true }))
        return route.fulfill({ status: 202, json: { ids: ['p2', 'p3'] } })
      }
      return route.fallback()
    })

    await page.goto(rp(`/design/${ISSUE}`))
    await page.getByTestId('count-1').click()
    await page.getByTestId('propose-directions').click()
    await expect(page.getByLabel('Option 1 name')).not.toHaveValue('')
    await page.getByTestId('build-options').click()
    await expect(page.getByTestId('demo-frame')).toBeVisible({ timeout: 90_000 })
    await expect(page.getByTestId('design-working')).toHaveCount(0, { timeout: 90_000 })

    await page.goto(rp(`/design/${ISSUE}?step=refine`))
    await page.getByTestId('publish-open').click()
    const dialog = page.getByTestId('publish-dialog')
    await expect(dialog).toBeVisible()
    await expect(page.getByTestId('publish-version')).toHaveValue('v1')
    await expect(page.getByTestId('publish-warning')).toContainText('Anyone with the link can open it.')

    // Download ZIP: the real package of the fake-built version
    const download = page.waitForEvent('download')
    await page.getByTestId('publish-zip').click()
    const file = await download
    expect(file.suggestedFilename()).toMatch(/-a-v1\.zip$/)
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mifal-dl-zip-'))
    const zip = path.join(dir, 'demo.zip')
    await file.saveAs(zip)
    const listing = execFileSync('unzip', ['-Z1', zip]).toString().split('\n')
    expect(listing).toContain('index.html')
    expect(listing.some((f) => f.endsWith('kit.js'))).toBe(true)
    expect(listing.some((f) => f.endsWith('pin.js'))).toBe(false)
    expect(posts).toContainEqual({ option: 'a', version: 'v1', mode: 'zip' })

    // Publish to the site: publishing, then live with the link
    await page.getByTestId('publish-site').click()
    const status = dialog.getByTestId('publish-status')
    await expect(status).toHaveAttribute('data-state', 'publishing')
    goLive = true
    await expect(status).toHaveAttribute('data-state', 'live', { timeout: 20_000 })
    await expect(dialog.getByTestId('publish-link')).toHaveAttribute('href', `https://x.github.io/r/demos/${ISSUE}-widget/a/1/`)
    await expect(dialog.getByTestId('copy-link')).toBeVisible()
    expect(posts).toContainEqual({ option: 'a', version: 'v1', mode: 'site' })

    // Esc closes it; the Refine step and the Versions card show the state
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(page.getByTestId('refine-publish-status')).toContainText('v1 is live')
    await expect(page.getByTestId('published-v1')).toContainText('Published')

    // Unpublish asks first
    await page.getByTestId('unpublish-v1').click()
    expect(deletes).toEqual([])
    await page.getByTestId('unpublish-yes-v1').click()
    await expect.poll(() => deletes).toEqual(['/published/a/1'])
    await expect(page.getByTestId('published-v1')).toContainText('Removing')
  })

  test('the dialog is a bottom sheet with 44 px controls at 360 px', async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 780 })
    await page.route(/\/api\/repos\/alpha\/publish\/settings$/, (route) => route.fulfill({
      json: { settings: { mode: 'download', dir: 'public', base_url: null }, effective_mode: 'download', reason: 'The folder public/ does not exist on main.' },
    }))
    await page.route(/\/api\/repos\/alpha\/issues\/1094\/design(\/.*)?$/, async (route) => {
      const p = new URL(route.request().url()).pathname.replace(/^.*\/issues\/1094\/design/, '')
      if (p === '') return route.fulfill({ json: { ticket: '1094', seq: 1, status: 'waiting', stage: 'Design studio', title: 'T', body: '', budget_usd: 5, spent_usd: 1, remaining_usd: 4, paused: false, jobs: [], options: [{ id: 'a', versions: ['v1'] }] } })
      if (p === '/published') return route.fulfill({ json: { published: [], folder_url: null } })
      return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
    })
    await page.goto(rp('/design/1094/view?option=a&version=v1'))
    await page.getByTestId('focus-publish').click()
    const dialog = page.getByTestId('publish-dialog')
    await expect(page.getByTestId('publish-site-reason')).toContainText('does not exist on main')
    await expect(page.getByTestId('publish-site')).toBeDisabled()
    await page.waitForFunction(() => document.getAnimations().every((a) => a.effect?.getComputedTiming().iterations === Infinity || a.playState === 'finished'))
    const box = (await dialog.boundingBox())!
    expect(Math.round(box.x)).toBe(0)
    expect(Math.round(box.y + box.height)).toBe(780)
    expect(Math.round(box.width)).toBe(360)
    for (const id of ['publish-zip', 'publish-option', 'publish-version']) {
      expect((await page.getByTestId(id).boundingBox())!.height, id).toBeGreaterThanOrEqual(44)
    }
    expect(await noHorizontalScroll(page)).toBe(true)
  })
})

