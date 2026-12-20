// The homepage's idea-to-page film (docs/site.md), the first video of its carousel. Run by scripts/site-hero.sh, never by the
// test suite:
//   node e2e/site-hero.ts [out-dir] [--theme dark|light] [--no-captions] [--keep-frames]
//
// One idea, start to finish, in the real mifal UI (no terminal): add a repo, write a ticket and sharpen it with the
// planner chat, design it in the studio (three directions, screenshots, an AI review, Finish), watch the build tickets
// run, approve what the brain learned, and end on the Sales report that was built. mifal runs in fake mode (fake
// GitHub and fake agents: no network, no cost) on a throwaway home; the fake designer and Coder write the page in
// e2e/film/storefront. Where agents work, the film jumps ahead (a time-lapse, marked on screen).
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync, spawn, type ChildProcess } from 'node:child_process'
import { chromium, type Frame, type Route } from '@playwright/test'
import { DSF, Director, H, Recorder, W, encode, freePort, git, parseOptions, refusePrivate, stageHtml, stopProcess, until, wait } from './film/kit.ts'
import * as C from './film/hero-content.ts'

const O = parseOptions(process.argv.slice(2), 'e2e/__video__')
const WEB_DIST = path.resolve(process.cwd(), 'dist')
const SERVER = path.resolve(process.cwd(), '../server')
const STOREFRONT = path.resolve(process.cwd(), 'e2e/film/storefront')
const ROOT = fs.mkdtempSync(path.join(fs.realpathSync('/tmp'), 'hero-'))
const USER_HOME = path.join(ROOT, 'u') // the server's HOME: the repo is ~/code/storefront in the UI
const REPO_DIR = path.join(USER_HOME, 'code', C.NAME)
const ORIGIN = path.join(ROOT, 'origins', `${C.NAME}.git`)
const MIFAL_HOME = path.join(ROOT, 'mifal')
const BRAIN = path.join(ROOT, 'brain')
const AGENT = path.join(ROOT, 'agent.json')
const FRAMES = path.join(ROOT, 'frames')
const REPO = C.NAME
// the ticket is the first issue after the shop's eight: the fake agent's design rules name it
const DESIGN = C.ISSUES.length + 1
const LAPSE = '<svg viewBox="0 0 16 16" fill="currentColor"><path d="M1 3.5v9l6-4.5zM8 3.5v9l6-4.5z"/></svg>Time-lapse'

function seed() {
  fs.mkdirSync(REPO_DIR, { recursive: true })
  fs.mkdirSync(path.dirname(ORIGIN), { recursive: true })
  C.writeRepo(REPO_DIR)
  git(REPO_DIR, 'init', '-b', 'main')
  git(REPO_DIR, 'add', '-A')
  git(REPO_DIR, 'commit', '-m', 'Fern & Co storefront')
  git(ROOT, 'init', '--bare', '-b', 'main', ORIGIN)
  git(REPO_DIR, 'push', ORIGIN, 'main')
  // what the folder check reads to offer the repo; swapped for the local bare repo once it is added
  git(REPO_DIR, 'remote', 'add', 'origin', `https://github.com/${C.SLUG}.git`)
  C.writeFakeGithub(REPO_DIR)
  const script = C.agentScript(DESIGN)
  script.responses.unshift(...C.busyRules())
  fs.writeFileSync(AGENT, JSON.stringify(script, null, 1))
  execFileSync('uv', ['run', 'python', '-c', C.brainSeedScript('known')], {
    cwd: SERVER, stdio: 'inherit', env: { ...process.env, MIFAL_BRAIN_DIR: BRAIN, MIFAL_HOME },
  })
}

/** mifal with HOME set to the throwaway user home, run from the venv directly (uv would look for its cache there). */
async function startMifal(port: number): Promise<ChildProcess> {
  const realHome = process.env.HOME ?? ''
  const child = spawn(path.join(SERVER, '.venv', 'bin', 'mifal'), ['ui', '--home', MIFAL_HOME, '--no-open', '--port', String(port)], {
    cwd: SERVER, stdio: 'ignore', detached: true,
    env: {
      ...process.env, HOME: USER_HOME, MIFAL_WEB_DIST: WEB_DIST, MIFAL_FAKE: '1', MIFAL_HOME, MIFAL_FAKE_AGENT: AGENT, MIFAL_POLL_INTERVAL_S: '1',
      MIFAL_CLAUDE_DIR: path.join(ROOT, 'claude'), MIFAL_BRAIN_DIR: BRAIN,
      PLAYWRIGHT_BROWSERS_PATH: process.env.PLAYWRIGHT_BROWSERS_PATH ?? path.join(realHome, 'Library', 'Caches', 'ms-playwright'),
      GIT_AUTHOR_NAME: 'mifal', GIT_AUTHOR_EMAIL: 'mifal@example.invalid', GIT_COMMITTER_NAME: 'mifal', GIT_COMMITTER_EMAIL: 'mifal@example.invalid',
    },
  })
  child.unref()
  await until('the server', async () => (await fetch(`http://127.0.0.1:${port}/api/health`)).ok)
  return child
}

async function main() {
  seed()
  const port = await freePort()
  const base = `http://127.0.0.1:${port}`
  const api = `${base}/api/repos/${REPO}`
  let server: ChildProcess | undefined
  const call = async (method: string, url: string, data?: unknown) => {
    const res = await fetch(url.startsWith('http') ? url : `${api}${url}`, { method, headers: { 'content-type': 'application/json', origin: base }, body: data === undefined ? undefined : JSON.stringify(data) })
    if (!res.ok) throw new Error(`${method} ${url}: ${res.status} ${await res.text()}`)
    return res.status === 204 ? null : res.json()
  }
  try {
    server = await startMifal(port)
    const settings = (await call('GET', `${base}/api/settings`)) as Record<string, unknown>
    await call('PUT', `${base}/api/settings`, { ...settings, max_concurrent_total: 6, port })

    const browser = await chromium.launch()
    try {
      const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: DSF, colorScheme: O.theme })
      // in the app's frame: no banners or tours, and no CLI line (this film is the UI's)
      await ctx.addInitScript(`try {
  localStorage.setItem('mifal:verify-banner-dismissed:${REPO}', '1'); localStorage.setItem('mifal.design.tour', 'done')
  if (location.port === '${port}') document.addEventListener('DOMContentLoaded', () => {
    const s = document.createElement('style')
    s.textContent = '[data-testid="cli-command"]{display:none!important}'
    document.head.appendChild(s)
  })
} catch {}`)
      await ctx.route('**/api/update', (route) => route.fulfill({ json: { status: 'current' } }))
      // the add sends explore: false. The server reads the repo's GitHub name from its origin, so the origin is still the
      // made-up GitHub URL while it adds; the explore runs off camera once the origin points at the local copy
      await ctx.route(`${base}/api/repos`, (route) => {
        const r = route.request()
        if (r.method() !== 'POST') return route.continue()
        return route.continue({ postData: JSON.stringify({ ...(r.postDataJSON() as object), explore: false }) })
      })
      // the fake librarian's notes read "Fake librarian note…": the Knowledge page shows the seeded ones only
      await ctx.route(`**/api/repos/${REPO}/brain`, async (route: Route) => {
        try {
          const res = await route.fetch()
          const b = (await res.json()) as { notes: { path: string }[]; pending: { notes: { path: string }[] } }
          const keep = (p: string) => C.NOTE_PATHS.some((n) => p.endsWith(n) || n.endsWith(p))
          b.notes = b.notes.filter((n) => keep(n.path))
          b.pending.notes = b.pending.notes.filter((n) => keep(n.path))
          await route.fulfill({ response: res, json: b })
        } catch { /* the page closed */ }
      })
      // Finish starts the build tickets right away (their switches are on)
      await ctx.route(`**/api/repos/${REPO}/issues/${DESIGN}/design/split/propose*`, async (route: Route) => {
        try {
          const res = await route.fetch()
          const p = (await res.json()) as { tickets: { start: boolean }[] }
          for (const t of p.tickets) t.start = true
          await route.fulfill({ response: res, json: p })
        } catch { /* the page closed */ }
      })

      const page = await ctx.newPage()
      const consoleLog: string[] = []
      page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') consoleLog.push(`[${m.type()}] ${m.location().url.slice(0, 120)}: ${m.text().slice(0, 300)}`) })
      page.on('pageerror', (e) => consoleLog.push(`[pageerror] ${e.message}`))
      // the stage is served from mifal's own origin: a design demo's CSP says frame-ancestors 'self', and the browser
      // checks it against every ancestor, the stage page included
      const STAGE = `${base}/__hero-stage`
      await ctx.route(STAGE, (route) => route.fulfill({ contentType: 'text/html', body: stageHtml(O, `${base}/`, 'mifal · localhost:8765') }))
      // the shop's built page, from the same origin too (Chrome keeps a made-up page from framing another local port)
      const SHOP = `${base}/__shop/reports/sales/`
      const types: Record<string, string> = { '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript' }
      await ctx.route(`${base}/__shop/**`, (route) => {
        const name = path.basename(new URL(route.request().url()).pathname) || 'index.html'
        const file = path.join(STOREFRONT, name === 'sales' ? 'index.html' : name)
        if (!fs.existsSync(file)) return route.fulfill({ status: 404 })
        return route.fulfill({ body: fs.readFileSync(file), contentType: types[path.extname(file)] ?? 'application/octet-stream' })
      })
      await page.goto(STAGE)
      const app = () => page.frames().find((f) => f !== page.mainFrame() && f.url().startsWith(base) && !f.url().includes('/__shop/'))!
      await until('the app frame', async () => !!app())
      await app().locator('[data-testid="hero-add-repo"]').waitFor({ state: 'visible', timeout: 30_000 })
      await app().evaluate(() => document.fonts.ready)
      await wait(900)
      await refusePrivate(app(), ['barakbl'])

      // a failed take leaves a screenshot of the stage behind, to see where it stopped
      ;(globalThis as any).__heroDebug = async () => {
        const out = path.join(O.out, 'debug-' + O.theme)
        fs.mkdirSync(out, { recursive: true })
        await page.screenshot({ path: path.join(out, 'stage.png') }).catch(() => {})
        await app().locator('body').innerText().then((s) => fs.writeFileSync(path.join(out, 'app.txt'), s)).catch(() => {})
        const frames = await Promise.all(page.frames().map(async (f) => {
          const info = await f.evaluate(() => ({ len: document.body?.innerHTML.length ?? -1, bg: getComputedStyle(document.body).backgroundColor, state: document.readyState })).catch((e) => ({ err: String(e).slice(0, 120) }))
          return `${f.url().slice(0, 140)} ${JSON.stringify(info)}`
        }))
        fs.writeFileSync(path.join(out, 'frames.txt'), frames.join('\n') + '\n\nconsole:\n' + consoleLog.join('\n'))
        console.error(`debug: ${out}`)
      }
      const d = new Director(page, app, O)
      const rec = new Recorder(await ctx.newCDPSession(page), FRAMES)
      // the film's pace: every hold on camera is this share of its written length (about two minutes in all)
      const PACE = 0.8
      const hold = (ms: number) => wait(ms * PACE)
      /** Work the film does not show (an agent thinking, a page loading, setup): it leaves the timeline. */
      const offCamera = async <T,>(fn: () => Promise<T>): Promise<T> => {
        rec.pause()
        try { return await fn() } finally { await wait(150); rec.resume() }
      }
      const skip = (what: string, done: () => Promise<unknown>, timeout = 90_000) => offCamera(() => until(what, async () => !!(await done()), timeout))
      const shown = (selector: string, timeout = 90_000) => offCamera(() => app().locator(selector).first().waitFor({ state: 'visible', timeout }))
      /** A long wait, marked on screen: the badge, then a jump with a flash. */
      const lapse = async (what: string, done: () => Promise<unknown>, show = 1200, timeout = 180_000) => {
        await d.badge(LAPSE)
        await wait(show)
        await skip(what, done, timeout)
        await wait(250)
        await d.cut()
      }
      const goto = async (url: string, ready: string) => {
        await page.evaluate(() => document.getElementById('view')!.classList.add('off'))
        await wait(380)
        await offCamera(async () => {
          await app().goto(`${base}${url}`)
          await app().locator(ready).first().waitFor({ state: 'visible', timeout: 60_000 })
          await wait(300)
        })
        await page.evaluate(() => document.getElementById('view')!.classList.remove('off'))
        await wait(420)
      }
      await page.evaluate(([x, y]) => (window as any).stage.cursor(x, y), [d.cur.x, d.cur.y])
      await rec.start()

      // 1. add the repo ------------------------------------------------------------------------------------------------
      rec.scene('add-repo')
      await d.caption('Point mifal at a repo.')
      await hold(900)
      await d.clickOn('[data-testid="hero-add-repo"]')
      await app().locator('[data-testid="add-repo-path"]').waitFor({ state: 'visible', timeout: 20_000 })
      await hold(500)
      await d.clickOn('[data-testid="add-repo-path"]', { fx: 0.3 })
      await app().locator('[data-testid="add-repo-path"]').fill('')
      await d.type(`~/code/${C.NAME}`, 18)
      await page.keyboard.press('Enter')
      await until('the folder verdict', async () => (await app().locator('[data-testid="verdict-loading"]').count()) === 0 && (await app().locator('[data-testid="offer-add"]').isVisible()), 30_000)
      await hold(400)
      await d.glow('[data-testid="offer-add"]')
      await hold(1100)
      await d.glow(null)
      await d.clickOn('[data-testid="choose-folder"]')
      await until('the board of the new repo', async () => app().url().includes(`/r/${REPO}/w/`), 60_000)
      // off camera: runs push to a local bare repo, five at a time, and the design board exists
      await offCamera(async () => {
        git(REPO_DIR, 'remote', 'set-url', 'origin', ORIGIN)
        const repoSettings = (await call('GET', '/settings')) as Record<string, unknown>
        await call('PUT', '/settings', { ...repoSettings, max_concurrent: 5 }).catch(() => fs.appendFileSync(path.join(REPO_DIR, '.mifal', 'config.yaml'), 'runtime:\n  max_concurrent: 5\n'))
        await call('POST', '/workflows', { id: C.STUDIO, name: 'Feature design', description: 'Design a feature before it is built', type: 'design', source: 'template' })
        await until('the design workflow to be active', async () => { await call('PUT', `/workflows/${C.STUDIO}/active`, { version: 1 }); return true }, 30_000)
        const run = (await call('POST', '/explore', { mode: 'full' })) as { seq: number }
        const file = path.join(REPO_DIR, '.mifal', 'runtime', 'explore', 'runs', String(run.seq), 'run.json')
        await until('the explore run', async () => {
          const s = fs.existsSync(file) ? (JSON.parse(fs.readFileSync(file, 'utf8')) as { status: string; error?: unknown }) : null
          if (s?.status === 'failed') throw new Error(`the explore run failed: ${JSON.stringify(s.error)}`)
          return s?.status === 'succeeded'
        }, 120_000)
      })
      await hold(1100)
      await goto(`/r/${REPO}/knowledge`, '[data-testid="profile-card"]')
      await d.caption('It learns how the repo is <em>built and tested.</em>')
      await d.focus('[data-testid="profile-card"]', 1.3, 900, 0.5, 0.4)
      await d.clickOn('[data-testid="profile-reverify"]')
      const verified = async () => {
        const rows = app().locator('[data-testid^="cmd-"]')
        const n = await rows.count()
        if (!n) return false
        for (let i = 0; i < n; i++) if (/running|pending|queued|checking/.test((await rows.nth(i).getAttribute('data-status')) ?? '')) return false
        return true
      }
      await lapse('the repo profile', verified, 1200)
      await d.badge(null)
      await d.focus('[data-testid="profile-card"]', 1.3, 700, 0.5, 0.45)
      await hold(1800)
      await d.camera(W / 2, H / 2, 1, 800)

      // 2. a ticket, sharpened in the planner chat -----------------------------------------------------------------------
      rec.scene('ticket')
      await goto(`/triage?repo=${REPO}`, '[data-testid="triage-new-ticket"]')
      await d.caption('Write a ticket…')
      await d.clickOn('[data-testid="triage-new-ticket"]')
      await app().locator('[data-testid="new-ticket-dialog"]').waitFor({ state: 'visible', timeout: 20_000 })
      await hold(400)
      await d.clickOn('[data-testid="ticket-title"]', { fx: 0.2 })
      await d.type(C.TICKET.title, 20)
      await d.clickOn('[data-testid="ticket-summary"]', { fx: 0.2, fy: 0.3 })
      await d.type(C.TICKET.summary, 44)
      await hold(300)
      await d.caption('…the planner chat makes it <em>ready for the coder.</em>')
      await d.clickOn('[data-testid="ticket-chat-toggle"]')
      await app().locator('[data-testid="ticket-chat"]').waitFor({ state: 'visible', timeout: 15_000 })
      await hold(500)
      await d.clickOn('[data-testid="ticket-chat"] button:has-text("Grill me")')
      await app().locator('[data-testid="grill-flow"]').waitFor({ state: 'visible', timeout: 15_000 })
      await hold(300)
      if (await app().locator('[data-testid="grill-level-shallow"]').count()) await d.clickOn('[data-testid="grill-level-shallow"]', { ms: 500 })
      await d.clickOn('[data-testid="grill-start"]', { ms: 500 })
      await hold(500)
      await shown('[data-testid="grill-round-header"]')
      await d.focus('[data-testid="ticket-chat"]', 1.2, 900, 0.3, 0.45)
      for (let q = 0; q < 2; q++) {
        await hold(900)
        await d.clickOn('[data-testid="grill-option-o1"]', { ms: 600 })
        await hold(350)
        await d.clickOn('[data-testid="grill-next"]', { ms: 500 })
      }
      if (await app().locator('[data-testid="grill-send"]').count()) { await hold(400); await d.clickOn('[data-testid="grill-send"]', { ms: 500 }) }
      await hold(500)
      await shown('[data-testid="grill-approve"]')
      await hold(700)
      await d.clickOn('[data-testid="grill-approve"]', { ms: 600 })
      await d.camera(W / 2, H / 2, 1, 900)
      await d.focus('[data-testid="new-ticket-dialog"]', 1.15, 700, 0.3, 0.45)
      await hold(1300)
      await d.camera(W / 2, H / 2, 1, 700)
      await d.clickOn('[data-testid="ticket-choose-board"]')
      await hold(400)
      await shown('[data-testid="triage-suggested"]')
      await hold(300)
      await d.caption('Design it <em>first.</em>')
      await d.glow('[data-testid="triage-suggested"]')
      await hold(1300)
      await d.glow(null)
      await d.clickOn('[data-testid="ticket-save-start"]')
      await hold(500)
      await skip('the design run to park at the studio', async () => {
        const s = (await call('GET', `/issues/${DESIGN}/design`).catch(() => null)) as { status?: string } | null
        return s?.status === 'waiting'
      }, 60_000)

      // 3. the design studio -----------------------------------------------------------------------------------------
      rec.scene('studio')
      await call('PUT', `/issues/${DESIGN}/design/settings`, { auto_review: false }).catch(() => {})
      await goto(`/r/${REPO}/design/${DESIGN}?step=brief`, '[data-testid="brief-start"], [data-testid="brief-text"]')
      await d.caption('The design studio writes the brief…')
      if (await app().locator('[data-testid="brief-start"]').count()) {
        await d.clickOn('[data-testid="grill-skip"]', { ms: 600 })
        await d.clickOn('[data-testid="count-3"]', { ms: 500 })
        await d.clickOn('[data-testid="start-go"]', { ms: 500 })
      }
      await hold(500)
      await shown('[data-testid="brief-approve"]')
      await hold(1400)
      await d.clickOn('[data-testid="brief-approve"]')
      await hold(600)
      await goto(`/r/${REPO}/design/${DESIGN}?step=options`, '[data-testid="options-setup"]')
      await d.caption('…proposes three directions…')
      await d.clickOn('[data-testid="count-3"]', { ms: 500 })
      await d.clickOn('[data-testid="propose-directions"]', { ms: 600 })
      await hold(500)
      await skip('the directions', async () => (await app().getByLabel('Option 3 name').inputValue()) !== '', 30_000)
      await hold(900)
      await d.clickOn('[data-testid="build-options"]')
      await app().locator('[data-testid^="option-card-"]').first().waitFor({ state: 'visible', timeout: 30_000 })
      await d.caption('…and builds each one as a live demo.')
      await lapse('three options built', async () => (await app().locator('[data-testid^="option-card-"][data-status="built"]').count()) === 3)
      await d.badge(null)
      await hold(600)
      rec.scene('options')  // the poster: three live demos side by side
      const cards = d.world(await d.box('[data-testid="side-by-side"]'))
      await d.camera(cards.x + cards.w * 0.18, cards.y + cards.h * 0.45, 1.25, 900)
      await hold(700)
      await d.camera(cards.x + cards.w * 0.82, cards.y + cards.h * 0.45, 1.25, 1500)
      await hold(500)
      await d.camera(W / 2, H / 2, 1, 800)
      await d.clickOn('[data-testid="option-pick-a"]')
      await hold(700)
      await d.clickOn('[data-testid="option-refine"]')
      await app().locator('[data-testid="start-review"]').waitFor({ state: 'visible', timeout: 30_000 })
      await hold(500)
      await d.caption('Screenshots on desktop and phone. <em>An AI review pins what to fix.</em>')
      await d.clickOn('[data-testid="start-review"]')
      await lapse('the review', async () => (await app().locator('[data-testid^="pin-"]').count()) >= 2 && !(await app().locator('[data-testid="review-running"]').isVisible()))
      await d.badge(null)
      await d.focus('[data-testid="changes-panel"]', 1.3, 900, 0.5, 0.3)
      await hold(1500)
      for (let i = 0; i < 4; i++) {
        const next = app().locator('[data-testid^="pin-"] [data-testid^="approve-"]')
        if (!(await next.count())) break
        await d.clickOn('[data-testid^="pin-"] [data-testid^="approve-"]', { ms: 550 })
        await until('the change approved', async () => (await next.count()) < 2 - i || (await next.count()) === 0, 10_000).catch(() => {})
        await hold(350)
      }
      await hold(400)
      await d.clickOn('[data-testid="apply-changes"]', { ms: 600 })
      await d.camera(W / 2, H / 2, 1, 800)
      await lapse('version 2', async () => {
        const o = (await call('GET', `/issues/${DESIGN}/design/options/a`)) as { versions?: unknown[]; building?: unknown }
        return (o.versions?.length ?? 0) >= 2 && !o.building
      }, 900)
      await d.badge(null)
      // off camera: the screenshots of v2 (auto review is off, so Apply took none)
      const v2 = `/issues/${DESIGN}/design/options/a/versions/v2/screenshots`
      await call('POST', v2)
      await skip('the screenshots of v2', async () => {
        const s = (await call('GET', v2)) as { status: string; error?: string }
        if (s.status === 'failed' || s.status === 'unavailable') throw new Error(`screenshots: ${s.status} ${s.error}`)
        return s.status === 'ok'
      }, 120_000)
      await goto(`/r/${REPO}/design/${DESIGN}?step=approve`, '[data-testid="approve-grid"]')
      await d.caption('Approve the screens, then <em>Finish</em> splits it into tickets.')
      await hold(700)
      await until('the screen ready to approve', async () => await app().locator('[data-testid="card-approve"]').first().isEnabled(), 20_000)
      await d.clickOn('[data-testid="card-approve"]')
      await until('the screen approved', async () => (await app().locator('[data-testid="finish-checklist"]').getAttribute('data-complete')) === 'true', 20_000)
      await hold(700)
      await d.clickOn('[data-testid="finish-design"]')
      if (await app().locator('[data-testid="finish-popup"]').isVisible().catch(() => false)) await d.clickOn('[data-testid="finish-continue"]', { ms: 500 })
      await hold(400)
      await shown('[data-testid="split-ticket-t3"]')
      await hold(500)
      await d.focus('[data-testid="finish-dialog"]', 1.2, 900, 0.5, 0.4)
      await hold(1400)
      await d.camera(W / 2, H / 2, 1, 600)
      await d.clickOn('[data-testid="finish-create"]')
      await hold(400)
      await shown('[data-testid="finish-result"]')
      await hold(900)
      // the docs PR stays open (fake mode merges nothing): close the design issue so the build tickets start
      C.closeIssue(REPO_DIR, DESIGN)
      for (const b of C.BUSY) await call('POST', `/issues/${b.n}/move`, { to: 'ready', workflow: 'default' }).catch(() => {})

      // 4. agents on the board ---------------------------------------------------------------------------------------
      rec.scene('board')
      await goto(`/r/${REPO}/w/default`, '[data-testid^="card-"]')
      await d.caption('Agents plan, code and review. <em>Checks prove it.</em>')
      await d.badge(LAPSE)
      const builds = async () => {
        const b = (await call('GET', '/workflows/default/board')) as { cards: { number: number; title?: string; column: string; run?: { status?: string } | null }[] }
        return b.cards.filter((c) => c.number > DESIGN && (c.title ?? '').length > 0 && c.run)
      }
      await skip('the build tickets to run', async () => (await builds()).length >= 3, 60_000)
      await hold(2600)
      const first = (await builds()).sort((a, b) => a.number - b.number)[0]
      // the jump: the first build ticket's run finishes (its card then stays put), and the run view shows all of it
      let status = ''
      await lapse('the first build ticket to finish', async () => {
        const r = (await builds()).find((c) => c.number === first.number)
        status = r?.run?.status ?? ''
        return status && !['running', 'queued', 'waiting'].includes(status)
      }, 900, 240_000)
      if (status !== 'succeeded') throw new Error(`build ticket #${first.number} ended ${status}: see .mifal/runtime/${first.number} under ${REPO_DIR}`)
      await hold(900)
      await d.clickOn(`[data-testid="card-${first.number}"]`, { fy: 0.3 })
      await app().getByRole('button', { name: 'Close run view' }).waitFor({ state: 'visible', timeout: 15_000 })
      const opened = await app().locator('[role="dialog"]').last().innerText()
      if (!opened.includes(first.title ?? '\u0000')) throw new Error(`the run view opened the wrong ticket (wanted #${first.number} ${first.title})`)
      await d.badge(null)
      await d.camera(W * 0.72, H * 0.5, 1.15, 900)
      await hold(2600)
      await d.camera(W / 2, H / 2, 1, 700)

      // 5. the brain ---------------------------------------------------------------------------------------------------
      rec.scene('brain')
      await offCamera(async () => execFileSync('uv', ['run', 'python', '-c', C.brainSeedScript('learned')], {
        cwd: SERVER, stdio: 'inherit', env: { ...process.env, MIFAL_BRAIN_DIR: BRAIN, MIFAL_HOME },
      }))
      await goto(`/r/${REPO}/knowledge`, '[data-testid="brain-pending"]')
      await d.caption('Every run teaches the repo’s brain. <em>You approve what it keeps.</em>')
      await d.focus('[data-testid="brain-pending"]', 1.25, 900, 0.5, 0.35)
      await hold(1500)
      await d.clickOn('[data-testid="approve"]')
      await hold(1300)
      await d.camera(W / 2, H / 2, 1, 700)

      // 6. what was built ----------------------------------------------------------------------------------------------
      rec.scene('result')
      const shopFrame = (): Frame => page.frames().find((f) => f.url().startsWith(SHOP))!
      await offCamera(async () => {
        await page.evaluate((u) => (window as any).stage.load2(u), SHOP)
        await until('the shop page', async () => !!shopFrame() && (await shopFrame().locator('#rows tr').count()) > 0, 20_000)
        // replay the chart's entrance as the page comes into view
        await shopFrame().evaluate(() => location.reload())
        await until('the shop page again', async () => (await shopFrame().locator('#rows tr').count()) > 0, 20_000)
      })
      await page.evaluate(() => (window as any).stage.show2(true, 'localhost:5173/reports/sales', false))
      await d.caption('Shipped: <em>the Sales report.</em>')
      const sf = new Director(page, shopFrame, O)
      sf.cur = d.cur
      await hold(1700)
      const chart = await sf.box('#chart', 'view2')
      await sf.move(chart.x + chart.w * 0.36, chart.y + chart.h * 0.45, 900)
      await hold(1100)
      await sf.clickOn('#region-switch [data-region="north"]', { which: 'view2' })
      await hold(1300)
      await sf.clickOn('#export', { which: 'view2' })
      await hold(1700)

      // 7. the end card ------------------------------------------------------------------------------------------------
      rec.scene('end')
      await d.caption(null)
      await page.evaluate(() => (window as any).stage.end(true))
      await hold(3400)
      await rec.stop()
      await ctx.close()
      encode(rec, O, 'idea-to-page', ROOT, 'options', 0.3)
    } catch (e) {
      await (globalThis as any).__heroDebug?.()
      throw e
    } finally {
      await browser.close()
    }
  } finally {
    stopProcess(server)
    if (process.env.HERO_KEEP) console.log(`kept ${ROOT}`)
    else try { fs.rmSync(ROOT, { recursive: true, force: true, maxRetries: 5, retryDelay: 400 }) } catch (e) { console.warn(`left ${ROOT}: ${(e as Error).message}`) }
  }
}

main().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
