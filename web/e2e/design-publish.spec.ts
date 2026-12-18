// Publishing a demo version (docs/design-studio.md, "Published demos"). Two things:
//  1. the package of a version, zipped by mifal's own code and opened from disk (file://) in Chromium: the demo runs under the CSP and the
//     review bar shows;
//  2. the Refine step with the studio API stubbed (like design-refine.spec.ts): Publish, Download ZIP, the published state after a fake
//     publish (publishing, then live with the link), and Unpublish. Nothing here waits on a timer: every step awaits what it shows.
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { expect, test } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'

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

  test('Refine: Publish, Download ZIP, the published state and Unpublish', async ({ page }) => {
    const ISSUE = 1094
    const T0 = '2026-12-01T10:00:00Z'
    const version = (id: string) => ({ id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1, summary: '', unreached: [], shots_checked: true, created_at: T0 })
    let published: Record<string, unknown>[] = []
    const posts: unknown[] = []
    const deletes: string[] = []
    let polls = 0
    await page.route(new RegExp(`/api/repos/alpha/publish/settings$`), (route) => route.fulfill({
      json: { settings: { mode: 'site', dir: 'public', base_url: 'https://x.github.io/r/' }, effective_mode: 'site', reason: null },
    }))
    await page.route(new RegExp(`/api/repos/alpha/issues/${ISSUE}/design(/.*)?$`), async (route) => {
      const p = new URL(route.request().url()).pathname.replace(new RegExp(`^.*/issues/${ISSUE}/design`), '')
      const method = route.request().method()
      const json = (body: unknown, status = 200) => route.fulfill({ status, json: body })
      if (p === '/publish' && method === 'POST') {
        const body = route.request().postDataJSON() as { option: string; version: string; mode: string }
        posts.push(body)
        if (body.mode === 'zip') {
          return route.fulfill({ status: 200, contentType: 'application/zip', headers: { 'content-disposition': 'attachment; filename="1094-saved-a-v2.zip"' }, body: Buffer.from('PK\x05\x06' + '\0'.repeat(18), 'binary') })
        }
        published = [{ option: 'a', version: '2', url: 'https://x.github.io/r/demos/1094-saved/a/2/', state: 'publishing', publish_id: 'p1', error: null, removing: false }]
        return json({ id: 'p1', issue: 3000, target: 'demos/1094-saved/a/2', url: 'https://x.github.io/r/demos/1094-saved/a/2/' }, 201)
      }
      if (p === '/published' && method === 'GET') {
        // the fake publish goes live on the second look
        if (published.length && published[0].state === 'publishing' && ++polls >= 2) published = [{ ...published[0], state: 'live' }]
        return json({ published, folder_url: 'https://x.github.io/r/demos/1094-saved/' })
      }
      if (p.startsWith('/published/') && method === 'DELETE') {
        deletes.push(p)
        published = published.map((x) => ({ ...x, removing: true }))
        return json({ ids: ['p2', 'p3'] }, 202)
      }
      if (p === '') {
        return json({ ticket: String(ISSUE), seq: 1, status: 'waiting', stage: 'Design studio', title: 'Saved searches', body: '', budget_usd: 5, spent_usd: 1, remaining_usd: 4, paused: false, jobs: [], options: [{ id: 'a', versions: ['v1', 'v2'] }] })
      }
      if (p === '/brief') return json({ markdown: '# Saved searches\n<!-- has-ui: true -->\n\n## Screens\n- **Board**: the list\n  - Default\n', has_ui: true, approved: true, comment_url: null, demos_exist: true })
      if (p === '/options') return json({ rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: 'Side panel', direction: 'A panel', round: 1 }] }], current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5 })
      if (p.endsWith('/screens')) return json({ screens: [], version: 'v2' })
      if (p.endsWith('/finish-gate')) return json({ can_finish: false, review_version: 'v2', blockers: [], carried: 0, missing_shots: [], open_questions: 0, unapproved: [] })
      if (p.endsWith('/pins')) return json([])
      if (p.endsWith('/review')) return json({ review: null, findings: [], gate: { can_finish: false, review_version: null, blockers: [] }, shots: { status: 'ok', error: '', shots: [], made_at: T0 }, auto: true })
      if (p.endsWith('/screenshots')) return json({ status: 'ok', error: '', shots: [], made_at: T0 })
      if (/\/options\/a$/.test(p)) return json({ id: 'a', versions: [version('v1'), version('v2')], building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0 })
      if (p.endsWith('/chat')) return json({ messages: [], paused: false })
      if (p.includes('/demo/')) return route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html><title>Demo</title><p>demo</p>' })
      return route.fulfill({ status: 404, json: { detail: 'not stubbed' } })
    })

    await page.goto(rp(`/design/${ISSUE}?step=refine`))
    await page.getByTestId('publish-open').click()
    const dialog = page.getByTestId('publish-dialog')
    await expect(dialog).toBeVisible()
    await expect(page.getByTestId('publish-version')).toHaveValue('v2')
    await expect(page.getByTestId('publish-warning')).toContainText('Anyone with the link can open it.')

    // Download ZIP
    const download = page.waitForEvent('download')
    await page.getByTestId('publish-zip').click()
    expect((await download).suggestedFilename()).toBe('1094-saved-a-v2.zip')
    expect(posts).toContainEqual({ option: 'a', version: 'v2', mode: 'zip' })

    // Publish to the site: publishing, then live with the link
    await page.getByTestId('publish-site').click()
    const status = dialog.getByTestId('publish-status')
    await expect(status).toHaveAttribute('data-state', 'publishing')
    await expect(status).toHaveAttribute('data-state', 'live', { timeout: 20_000 })
    await expect(dialog.getByTestId('publish-link')).toHaveAttribute('href', 'https://x.github.io/r/demos/1094-saved/a/2/')
    await expect(dialog.getByTestId('copy-link')).toBeVisible()
    expect(posts).toContainEqual({ option: 'a', version: 'v2', mode: 'site' })

    // Esc closes it; the Refine step and the Versions card show the state
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await expect(page.getByTestId('refine-publish-status')).toContainText('v2 is live')
    await expect(page.getByTestId('published-v2')).toContainText('Published')

    // Unpublish asks first
    await page.getByTestId('unpublish-v2').click()
    expect(deletes).toEqual([])
    await page.getByTestId('unpublish-yes-v2').click()
    await expect.poll(() => deletes).toEqual(['/published/a/2'])
    await expect(page.getByTestId('published-v2')).toContainText('Removing')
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

