// The homepage's CLI + UI film, the first video of its carousel (public/, docs/site.md). Run by scripts/site-video.sh, never by the test suite:
//   node e2e/site-video.ts [out-dir] [--theme dark|light] [--no-captions] [--keep-frames]
//
// Starts mifal in fake mode (fake GitHub and fake agents: no network, no cost) on a throwaway home with a demo repo
// (acme/orbit), then films one issue going through it. The terminal on screen runs the real mifal CLI against that
// server: `mifal triage set` sends the issue to a board, and `mifal issue watch` prints the run as it happens. The
// cursor drags the card to Ready in the real UI. Only the merge line at the end is drawn over the board (fake mode
// runs no real merge stage), as the merge screenshot is.
//
// Frames come from Chrome's screencast at 2x, so text stays sharp. ffmpeg turns them into a ProRes master for
// editing, an MP4 and a WebM for the web, a poster (the first frame) and chapters.json (when each scene starts).
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { execFileSync, spawn, type ChildProcess } from 'node:child_process'
import { chromium, type CDPSession, type Frame, type Page } from '@playwright/test'

// ---- options -----------------------------------------------------------------------------------------------------

const argv = process.argv.slice(2)
const valueAfter = (name: string) => { const i = argv.indexOf(name); return i >= 0 ? argv[i + 1] : undefined }
const THEME = (valueAfter('--theme') ?? 'dark') as 'dark' | 'light'
const CAPTIONS = !argv.includes('--no-captions')
const KEEP_FRAMES = argv.includes('--keep-frames')
const positional = argv.filter((a, i) => !a.startsWith('--') && argv[i - 1] !== '--theme')
const OUT = path.resolve(positional[0] ?? 'e2e/__video__')
if (!['dark', 'light'].includes(THEME)) throw new Error(`--theme is dark or light, not ${THEME}`)

// the stage: 1440 x 810 CSS px filmed at 2x = 2880 x 1620
const W = 1440
const H = 810
const DSF = 2
// the browser window on the stage, and the app inside it (drawn at its own size, scaled down to fit)
const BROWSER = { x: 36, y: 92, w: W - 72, h: H - 92 - 28 }
const BAR = 38
const APP_W = 1880
const APP_SCALE = BROWSER.w / APP_W
const APP_H = Math.round((BROWSER.h - BAR) / APP_SCALE)

// ---- the demo repo (as in site-shots.ts) ------------------------------------------------------------------------

const WEB_DIST = path.resolve(process.cwd(), 'dist')
const SERVER = path.resolve(process.cwd(), '../server')
const ROOT = fs.mkdtempSync(path.join(fs.realpathSync('/tmp'), 'demo-'))
const HOME = path.join(ROOT, 'home')
const REPO_DIR = path.join(ROOT, 'orbit')
const ORIGIN = path.join(ROOT, 'origins', 'orbit.git')
const AGENT = path.join(ROOT, 'agent.yaml')
const FRAMES = path.join(ROOT, 'frames')
const REPO = 'orbit'
const GH = { owner: 'acme', name: 'orbit' }
const BOARD = `/r/${REPO}/w/default`
// the hero is a new ticket, created once the server runs (after the triage watermark), so it lands in Triage;
// the fake GitHub numbers it after the twelve seeded issues
const HERO = 13
const HERO_TITLE = 'Add a search box to the orbit list'
const HERO_BODY = 'Filter the orbit list by name as you type, and keep the filter in the URL so a search can be shared.'
let BASE_URL = ''

const ISSUES: [string, string, string[]][] = [
  ['Show a status badge on each orbit', 'Active, paused or failed, with the colour from the design tokens.', ['enhancement', 'ui']],
  ['Retry failed webhook deliveries', 'Webhooks that return 5xx are dropped. Retry with backoff.', ['bug']],
  ['Paginate the /orbits endpoint', 'Add limit and cursor parameters and return next_cursor.', ['enhancement', 'api']],
  ['Fix the login redirect', 'After login the user lands on the start page instead of where they were.', ['bug']],
  ['Add the export button', 'Download the current list as CSV.', ['enhancement']],
  ['Pick a date format for exports', 'Exports show dates in three formats. Choose one.', ['enhancement']],
  ['Rate-limit the sign-in endpoint', '5 attempts per minute per IP, then 429 with Retry-After.', ['security']],
  ['Dark mode: card borders disappear', 'In the dark theme the card border has the background colour.', ['bug', 'ui']],
  ['Document how to run the tests', 'Add a short Development section to the README.', ['documentation']],
  ['Upgrade to Node 22', 'CI still runs Node 18, which is end of life.', ['chore']],
  ['Keyboard navigation for the grid', 'Arrow keys move focus between cards, Enter opens one.', ['accessibility', 'ui']],
  ['Show the build time in the footer', 'Display when the app was built.', ['ui']],
]
const AUTHORS = ['maya', 'noam', 'dana', 'sam']

function git(cwd: string, ...args: string[]) {
  execFileSync('git', args, {
    cwd, stdio: 'ignore',
    env: { ...process.env, GIT_AUTHOR_NAME: 'demo', GIT_AUTHOR_EMAIL: 'demo@example.invalid', GIT_COMMITTER_NAME: 'demo', GIT_COMMITTER_EMAIL: 'demo@example.invalid' },
  })
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const s = net.createServer()
    s.once('error', reject)
    s.listen(0, '127.0.0.1', () => {
      const { port } = s.address() as net.AddressInfo
      s.close(() => resolve(port))
    })
  })
}

async function until<T>(what: string, fn: () => Promise<T | false | null | undefined>, timeoutMs = 120_000): Promise<T> {
  const deadline = Date.now() + timeoutMs
  for (;;) {
    const v = await fn().catch(() => false)
    if (v) return v
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}`)
    await new Promise((r) => setTimeout(r, 250))
  }
}

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms))

function seed() {
  fs.mkdirSync(REPO_DIR, { recursive: true })
  fs.mkdirSync(path.dirname(ORIGIN), { recursive: true })
  fs.mkdirSync(HOME, { recursive: true })
  fs.mkdirSync(FRAMES, { recursive: true })
  fs.writeFileSync(path.join(REPO_DIR, 'README.md'), '# orbit\n\nA demo project for the mifal homepage.\n')
  fs.writeFileSync(path.join(REPO_DIR, 'package.json'), JSON.stringify({ name: 'orbit', version: '0.1.0', private: true, scripts: { test: 'node -e "process.exit(0)"' } }, null, 2) + '\n')
  fs.writeFileSync(path.join(REPO_DIR, '.gitignore'), 'node_modules/\n.mifal/runtime/\n.mifal/mifal.db*\n')
  git(REPO_DIR, 'init', '-b', 'main')
  git(REPO_DIR, 'add', '-A')
  git(REPO_DIR, 'commit', '-m', 'Initial commit')
  git(ROOT, 'init', '--bare', '-b', 'main', ORIGIN)
  git(REPO_DIR, 'remote', 'add', 'origin', ORIGIN)
  git(REPO_DIR, 'push', '-u', 'origin', 'main')

  const t = Date.now() - 4 * 24 * 3600 * 1000
  const slug = `${GH.owner}/${GH.name}`
  const issues = ISSUES.map(([title, body, labels], i) => {
    const ts = new Date(t + i * 5 * 3600 * 1000).toISOString()
    return {
      number: i + 1, title, body, state: 'open', url: `https://github.com/${slug}/issues/${i + 1}`,
      author: AUTHORS[i % AUTHORS.length], labels, assignees: [], comments_count: 0, created_at: ts, updated_at: ts, comments: [],
    }
  })
  const state = {
    repo: { owner: GH.owner, name: GH.name, default_branch: 'main', viewer_login: 'mifal-bot', url: `https://github.com/${slug}` },
    issues, labels: {}, prs: [], reviews: {}, review_comments: {}, next_id: 1000, calls: [], blocked_by: {},
  }
  const fg = path.join(REPO_DIR, '.mifal', 'runtime', 'fake-github.json')
  fs.mkdirSync(path.dirname(fg), { recursive: true })
  fs.writeFileSync(fg, JSON.stringify(state, null, 2))

  // The hero issue (#13) is paced for the camera; #2 and #3 stay in the Coder step and #7 in the Planner step the whole time.
  fs.writeFileSync(
    AGENT,
    `defaults: {delay_s: 0.3, cost_usd: 0.04, turns: 6}
responses:
  - match: {role: triager}
    structured: {board: default, reason: "A small UI feature with clear acceptance: Development plans, codes and reviews it.", confidence: 0.93, runner_ups: []}
  - match: {issue: ${HERO}, role: planner}
    delay_s: 8
  - match: {issue: ${HERO}, role: coder}
    delay_s: 6
    text: "Added the search box: it filters the orbit list as you type and keeps the filter in the URL."
    edits: [{path: "src/search.js", append: "export const matches = (orbit, q) => orbit.name.toLowerCase().includes(q.toLowerCase())\\n"}]
  - match: {issue: ${HERO}}
    delay_s: 1.6
  - match: {issue: 2, role: coder}
    delay_s: 3600
  - match: {issue: 3, role: coder}
    delay_s: 3600
  - match: {issue: 7, role: planner}
    delay_s: 3600
  - match: {role: coder}
    text: "Implemented the change."
    edits: [{path: "MIFAL_FAKE.md", append: "- {ticket} attempt {attempt}\\n"}]
`,
  )

  const env = { ...process.env, MIFAL_FAKE: '1', MIFAL_HOME: HOME }
  execFileSync('uv', ['run', 'mifal', 'repo', 'add', REPO_DIR, '--id', REPO, '--no-explore', '--home', HOME], { cwd: SERVER, stdio: 'inherit', env })
  fs.appendFileSync(path.join(REPO_DIR, '.mifal', 'config.yaml'), `runtime:\n  repo: ${slug}\n  max_concurrent: 5\n`)
}

async function startServer(port: number): Promise<ChildProcess> {
  const child = spawn('uv', ['run', 'mifal', 'ui', '--home', HOME, '--no-open', '--port', String(port)], {
    cwd: SERVER, stdio: 'ignore', detached: true,
    env: {
      ...process.env, MIFAL_WEB_DIST: WEB_DIST, MIFAL_FAKE: '1', MIFAL_HOME: HOME, MIFAL_FAKE_AGENT: AGENT, MIFAL_POLL_INTERVAL_S: '1',
      MIFAL_CLAUDE_DIR: path.join(ROOT, 'claude'), MIFAL_BRAIN_DIR: path.join(ROOT, 'brain'),
    },
  })
  child.unref()
  await until('the server', async () => (await fetch(`http://127.0.0.1:${port}/api/health`)).ok)
  return child
}

function stopServer(child: ChildProcess | undefined) {
  if (!child?.pid) return
  try { process.kill(-child.pid, 'SIGTERM') } catch { /* already gone */ }
}

interface Card { number: number; column: string; title?: string; run?: { status?: string } | null; [k: string]: unknown }
interface Board { columns: { id: string; kind: string; name?: string }[]; cards: Card[]; [k: string]: unknown }

// ---- the stage ---------------------------------------------------------------------------------------------------

const MARK = '<svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="var(--brand)"/><path d="M7 23V13.5c0-1.4 1-2.5 2.4-2.5s2.1 1 2.1 2.2V23m0-9.8c0-1.3 1.1-2.2 2.5-2.2s2.5.9 2.5 2.2V23m0-9.8c0-1.3 1.1-2.2 2.5-2.2 1.4 0 2.5.9 2.5 2.2V23" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>'

function stageHtml(appUrl: string) {
  const dark = THEME === 'dark'
  return `<!doctype html><html><head><meta charset="utf-8"><style>
:root { --brand: oklch(0.55 0.2 275); --ink: ${dark ? '#f4f5f7' : '#14151a'}; --muted: ${dark ? '#9aa0ad' : '#5b6170'};
  --win: ${dark ? '#121318' : '#ffffff'}; --bar: ${dark ? '#1b1c22' : '#eef0f3'}; --line: ${dark ? 'rgba(255,255,255,.09)' : 'rgba(10,12,20,.10)'};
  --term: ${dark ? 'rgba(13,14,18,.97)' : 'rgba(20,21,27,.97)'}; }
* { box-sizing: border-box; }
html, body { margin: 0; width: ${W}px; height: ${H}px; overflow: hidden; }
body { font-family: -apple-system, "SF Pro Display", "Inter", system-ui, sans-serif; color: var(--ink);
  background: ${dark
    ? 'radial-gradient(1200px 700px at 78% -10%, oklch(0.32 0.12 275 / .9), transparent 60%), radial-gradient(900px 600px at -5% 110%, oklch(0.30 0.10 220 / .55), transparent 60%), #0a0b0f'
    : 'radial-gradient(1200px 700px at 78% -10%, oklch(0.88 0.07 275), transparent 60%), radial-gradient(900px 600px at -5% 110%, oklch(0.92 0.05 220), transparent 60%), #f5f6f9'}; }
#camera { position: absolute; inset: 0; transform-origin: 0 0; will-change: transform;
  transition: transform var(--cam, 1100ms) cubic-bezier(.65, 0, .35, 1); }
.win { position: absolute; border-radius: 14px; overflow: hidden; background: var(--win);
  box-shadow: 0 40px 90px rgba(0,0,0,${dark ? '.55' : '.18'}), 0 0 0 1px var(--line); }
.bar { height: ${BAR}px; display: flex; align-items: center; padding: 0 14px; background: var(--bar); border-bottom: 1px solid var(--line); }
.dots { display: flex; gap: 8px; } .dots i { width: 12px; height: 12px; border-radius: 50%; display: block; }
.dots i:nth-child(1) { background: #ff5f57; } .dots i:nth-child(2) { background: #febc2e; } .dots i:nth-child(3) { background: #28c840; }
.addr { position: absolute; left: 50%; transform: translateX(-50%); font-size: 12.5px; color: var(--muted); display: flex; gap: 7px; align-items: center;
  background: ${dark ? 'rgba(255,255,255,.05)' : 'rgba(0,0,0,.04)'}; padding: 5px 90px; border-radius: 7px; }
.addr svg { width: 14px; height: 14px; }
#browser { left: ${BROWSER.x}px; top: ${BROWSER.y}px; width: ${BROWSER.w}px; height: ${BROWSER.h}px; }
#view { position: absolute; top: ${BAR}px; left: 0; width: ${APP_W}px; height: ${APP_H}px; border: 0; transform: scale(${APP_SCALE}); transform-origin: 0 0;
  transition: opacity .35s; }
#view.fade { opacity: 0; }
#caption { position: absolute; z-index: 25; top: 20px; left: 50%; font-size: 29px; font-weight: 650; letter-spacing: -.015em; white-space: nowrap;
  padding: 9px 26px 11px; border-radius: 999px; background: ${dark ? 'rgba(12,13,18,.72)' : 'rgba(255,255,255,.78)'};
  backdrop-filter: blur(14px) saturate(1.4); box-shadow: 0 10px 30px rgba(0,0,0,${dark ? '.35' : '.12'}), 0 0 0 1px var(--line);
  opacity: 0; transform: translate(-50%, 8px); transition: opacity .45s, transform .45s; }
#caption.show { opacity: 1; transform: translate(-50%, 0); }
#caption em { font-style: normal; color: ${dark ? 'oklch(0.78 0.13 275)' : 'oklch(0.5 0.2 275)'}; }
#term { left: 56px; top: ${H - 330}px; width: 672px; height: 286px; background: var(--term); color: #d9dce3;
  box-shadow: 0 40px 90px rgba(0,0,0,.5), 0 0 0 1px rgba(255,255,255,.10);
  opacity: 0; transform: translateY(40px) scale(.98); transition: opacity .45s, transform .6s cubic-bezier(.2, .8, .2, 1); }
#term.show { opacity: 1; transform: none; }
#term .bar { background: rgba(255,255,255,.04); border-bottom: 1px solid rgba(255,255,255,.07); }
#term .title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 12.5px; color: #8b909c; }
#term pre { margin: 0; padding: 12px 18px; height: ${286 - BAR}px; overflow: hidden; font: 14.5px/1.6 "SF Mono", Menlo, monospace; white-space: pre-wrap;
  display: flex; flex-direction: column; justify-content: flex-end; }
#term .p { color: #7ee0b5; } #term .ok { color: #7ee0b5; } #term .run { color: #8fb4ff; } #term .dim { color: #8b909c; } #term .bad { color: #ff8f8f; }
#term .link { color: #c4a7ff; }
#term .caret { display: inline-block; width: 8px; height: 17px; background: #d9dce3; vertical-align: -3px; animation: blink 1s steps(1) infinite; }
@keyframes blink { 50% { opacity: 0; } }
#cursor { position: absolute; left: 0; top: 0; width: 30px; height: 30px; z-index: 20; pointer-events: none; transform: translate(-100px, -100px);
  filter: drop-shadow(0 3px 5px rgba(0,0,0,.35)); }
#ripple { position: absolute; z-index: 19; width: 44px; height: 44px; margin: -22px 0 0 -22px; border-radius: 50%; pointer-events: none;
  border: 3px solid oklch(0.7 0.17 275); opacity: 0; }
#ripple.go { animation: ripple .55s ease-out; }
@keyframes ripple { from { opacity: .9; transform: scale(.3); } to { opacity: 0; transform: scale(1.5); } }
#glow { position: absolute; z-index: 18; border-radius: 12px; pointer-events: none; opacity: 0;
  box-shadow: 0 0 0 3px oklch(0.7 0.17 275), 0 0 30px 6px oklch(0.6 0.2 275 / .55); transition: opacity .4s; }
#glow.show { opacity: 1; }
#end { position: absolute; inset: 0; z-index: 30; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px;
  background: ${dark ? 'radial-gradient(900px 500px at 50% 40%, oklch(0.28 0.11 275), #0a0b0f 70%)' : 'radial-gradient(900px 500px at 50% 40%, oklch(0.93 0.05 275), #f5f6f9 70%)'};
  opacity: 0; transition: opacity .8s; pointer-events: none; }
#end.show { opacity: 1; }
#end .logo { display: flex; align-items: center; gap: 18px; font-size: 64px; font-weight: 700; letter-spacing: -.03em; transform: translateY(10px); transition: transform 1s cubic-bezier(.2,.8,.2,1); }
#end.show .logo { transform: none; }
#end .logo svg { width: 72px; height: 72px; }
#end .he { font-weight: 500; color: var(--muted); font-size: 44px; }
#end .tag { font-size: 26px; color: var(--muted); }
#end .tag b { color: var(--ink); font-weight: 600; }
#end .meta { margin-top: 10px; font-size: 16px; color: var(--muted); letter-spacing: .06em; text-transform: uppercase; }
</style></head><body>
<div id="caption"></div>
<div id="camera">
  <div class="win" id="browser">
    <div class="bar"><div class="dots"><i></i><i></i><i></i></div>
      <div class="addr"><svg viewBox="0 0 32 32">${MARK.replace(/^<svg[^>]*>|<\/svg>$/g, '')}</svg>mifal · acme/orbit</div></div>
    <iframe id="view" src="${appUrl}"></iframe>
  </div>
</div>
<div class="win" id="term"><div class="bar"><div class="dots"><i></i><i></i><i></i></div><div class="title">~/orbit — zsh</div></div><pre id="out"></pre></div>
<div id="glow"></div>
<div id="ripple"></div>
<svg id="cursor" viewBox="0 0 28 28"><path d="M6 3.5v19.2l4.6-4.4 3.1 7.2 3.4-1.5-3.1-7.1 6.4-.3z" fill="#fff" stroke="#111" stroke-width="1.6" stroke-linejoin="round"/></svg>
<div id="end"><div class="logo">${MARK}<span>mifal</span><span class="he" lang="he" dir="rtl">מפעל</span></div>
  <div class="tag">A factory for <b>AI workflows</b> on your GitHub issues.</div>
  <div class="meta">Local · open source · MIT</div></div>
<script>
const $ = (id) => document.getElementById(id)
const esc = (s) => s.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))
window.stage = {
  caption(html) {
    const el = $('caption')
    if (!html) { el.classList.remove('show'); return }
    const show = () => { el.innerHTML = html; el.classList.add('show') }
    if (el.classList.contains('show')) { el.classList.remove('show'); setTimeout(show, 420) } else show()
  },
  camera(tx, ty, s, ms) { const c = $('camera'); c.style.setProperty('--cam', ms + 'ms'); c.style.transform = 'translate(' + tx + 'px,' + ty + 'px) scale(' + s + ')' },
  cursor(x, y) { $('cursor').style.transform = 'translate(' + (x - 7) + 'px,' + (y - 4) + 'px)' },
  ripple(x, y) { const r = $('ripple'); r.style.left = x + 'px'; r.style.top = y + 'px'; r.classList.remove('go'); void r.offsetWidth; r.classList.add('go') },
  glow(b) { const g = $('glow'); if (!b) { g.classList.remove('show'); return } Object.assign(g.style, { left: b.x - 4 + 'px', top: b.y - 4 + 'px', width: b.w + 8 + 'px', height: b.h + 8 + 'px' }); g.classList.add('show') },
  term(show) { $('term').classList.toggle('show', show) },
  lines: [],
  render(typing) {
    const out = this.lines.slice(-12).join('\\n')
    $('out').innerHTML = '<div>' + out + (typing !== undefined ? (out ? '\\n' : '') + '<span class="p">❯</span> ' + esc(typing) + '<span class="caret"></span>' : '') + '</div>'
  },
  clear() { this.lines = []; this.render('') },
  typed(cmd) { this.lines.push('<span class="p">❯</span> ' + esc(cmd)); this.render() },
  line(text) {
    let cls = ''
    if (/succeeded|passed|^Triaged|approved/.test(text)) cls = 'ok'
    else if (/started|running|^state:/.test(text)) cls = 'run'
    else if (/failed|error/.test(text)) cls = 'bad'
    else if (/^PR|https?:/.test(text)) cls = 'link'
    this.lines.push(cls ? '<span class="' + cls + '">' + esc(text) + '</span>' : esc(text))
    this.render()
  },
  end(show) { $('end').classList.toggle('show', show) },
  fade(on) { $('view').classList.toggle('fade', on) },
}
</script></body></html>`
}

// ---- recording -----------------------------------------------------------------------------------------------------

class Recorder {
  frames: { file: string; t: number }[] = []
  chapters: { at: number; scene: string }[] = []
  endedAt = 0
  cdp: CDPSession
  constructor(cdp: CDPSession) { this.cdp = cdp }
  async start() {
    this.cdp.on('Page.screencastFrame', (f) => {
      const file = path.join(FRAMES, `f${String(this.frames.length).padStart(6, '0')}.jpg`)
      fs.writeFileSync(file, Buffer.from(f.data, 'base64'))
      this.frames.push({ file, t: f.metadata.timestamp ?? Date.now() / 1000 })
      this.cdp.send('Page.screencastFrameAck', { sessionId: f.sessionId }).catch(() => {})
    })
    await this.cdp.send('Page.startScreencast', { format: 'jpeg', quality: 94, maxWidth: W * DSF, maxHeight: H * DSF, everyNthFrame: 1 })
  }
  scene(name: string) { this.chapters.push({ at: Date.now() / 1000, scene: name }); console.log(`scene: ${name}`) }
  async stop() {
    this.endedAt = Date.now() / 1000
    await this.cdp.send('Page.stopScreencast').catch(() => {})
  }
}

function encode(rec: Recorder) {
  if (rec.frames.length < 2) throw new Error('no frames were recorded')
  const t0 = rec.frames[0].t
  const list = rec.frames.map((f, i) => {
    const next = i + 1 < rec.frames.length ? rec.frames[i + 1].t : rec.endedAt
    return `file '${f.file}'\nduration ${Math.max(next - f.t, 0.001).toFixed(4)}`
  })
  list.push(`file '${rec.frames[rec.frames.length - 1].file}'`)
  const listFile = path.join(ROOT, 'frames.txt')
  fs.writeFileSync(listFile, list.join('\n') + '\n')
  fs.mkdirSync(OUT, { recursive: true })
  const base = path.join(OUT, `cli-ui-${THEME}${CAPTIONS ? '' : '-clean'}`)
  const input = ['-y', '-hide_banner', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', listFile]
  const run = (what: string, args: string[]) => { console.log(`encoding ${what}`); execFileSync('ffmpeg', [...input, ...args], { stdio: 'inherit' }) }
  run('the master (ProRes 422 HQ, 2880x1620, 60 fps)', ['-vf', 'fps=60,format=yuv422p10le', '-c:v', 'prores_ks', '-profile:v', '3', `${base}-master.mov`])
  // CRF 24 with the animation tune: the small UI text looks the same as at CRF 20, at half the size (the site
  // serves this file, and git keeps every take)
  run('the MP4 (H.264, 1920x1080, 30 fps)', ['-vf', 'fps=30,scale=1920:1080:flags=lanczos,format=yuv420p', '-c:v', 'libx264', '-preset', 'veryslow', '-crf', '24', '-tune', 'animation', '-movflags', '+faststart', '-an', `${base}.mp4`])
  run('the WebM (VP9, 1920x1080, 30 fps)', ['-vf', 'fps=30,scale=1920:1080:flags=lanczos', '-c:v', 'libvpx-vp9', '-b:v', '0', '-crf', '36', '-row-mt', '1', '-deadline', 'good', '-cpu-used', '2', '-an', `${base}.webm`])
  execFileSync('ffmpeg', ['-y', '-hide_banner', '-loglevel', 'error', '-i', rec.frames[0].file, '-vf', 'scale=1920:1080:flags=lanczos', '-q:v', '3', `${base}-poster.jpg`])
  const chapters = rec.chapters.map((c) => ({ at: +(c.at - t0).toFixed(2), scene: c.scene }))
  fs.writeFileSync(`${base}-chapters.json`, JSON.stringify({ theme: THEME, captions: CAPTIONS, duration: +(rec.endedAt - t0).toFixed(2), chapters }, null, 2) + '\n')
  if (KEEP_FRAMES) {
    const keep = `${base}-frames`
    fs.rmSync(keep, { recursive: true, force: true })
    fs.cpSync(FRAMES, keep, { recursive: true })
  }
  for (const f of fs.readdirSync(OUT).filter((f) => f.startsWith(path.basename(base)))) {
    console.log(`  ${path.join(OUT, f)}  ${(fs.statSync(path.join(OUT, f)).size / 1e6).toFixed(1)} MB`)
  }
}

// ---- moving things on the stage --------------------------------------------------------------------------------------

const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)

class Director {
  cur = { x: W * 0.62, y: H * 0.72 }
  cam = { tx: 0, ty: 0, s: 1 }
  page: Page
  frame: () => Frame
  constructor(page: Page, frame: () => Frame) { this.page = page; this.frame = frame }

  /** An element of the app, in stage coordinates (the iframe's scale and the camera included). */
  async box(selector: string) {
    const r = await this.frame().locator(selector).first().evaluate((el) => {
      const b = el.getBoundingClientRect()
      return { x: b.x, y: b.y, w: b.width, h: b.height }
    })
    const f = await this.page.evaluate(() => {
      const el = document.getElementById('view') as HTMLIFrameElement
      const b = el.getBoundingClientRect()
      return { x: b.x, y: b.y, s: b.width / el.offsetWidth }
    })
    return { x: f.x + r.x * f.s, y: f.y + r.y * f.s, w: r.w * f.s, h: r.h * f.s }
  }

  /** A box measured on screen, back in unzoomed stage coordinates (what `camera` takes). */
  world(b: { x: number; y: number; w: number; h: number }) {
    const { tx, ty, s } = this.cam
    return { x: (b.x - tx) / s, y: (b.y - ty) / s, w: b.w / s, h: b.h / s }
  }

  caption(html: string | null) {
    return CAPTIONS ? this.page.evaluate((h) => (window as any).stage.caption(h), html) : Promise.resolve()
  }

  /** Zoom the camera to `scale`, centred on (fx, fy) in unzoomed stage coordinates, kept inside the stage. */
  async camera(fx: number, fy: number, scale: number, ms = 1100) {
    const tx = Math.min(0, Math.max(W - W * scale, W / 2 - fx * scale))
    const ty = Math.min(0, Math.max(H - H * scale, H / 2 - fy * scale))
    this.cam = { tx, ty, s: scale }
    await this.page.evaluate(([a, b, s, d]) => (window as any).stage.camera(a, b, s, d), [tx, ty, scale, ms])
    await wait(ms + 60)
  }

  /** Glide the cursor (and the real mouse, for hover and drag) along a slight arc. */
  async move(x: number, y: number, ms = 750) {
    const from = { ...this.cur }
    const dx = x - from.x
    const dy = y - from.y
    const ctrl = { x: from.x + dx / 2 - dy * 0.12, y: from.y + dy / 2 + dx * 0.12 }
    const start = Date.now()
    for (;;) {
      const t = Math.min(1, (Date.now() - start) / ms)
      const e = easeInOut(t)
      const px = (1 - e) * (1 - e) * from.x + 2 * (1 - e) * e * ctrl.x + e * e * x
      const py = (1 - e) * (1 - e) * from.y + 2 * (1 - e) * e * ctrl.y + e * e * y
      await this.page.evaluate(([a, b]) => (window as any).stage.cursor(a, b), [px, py])
      await this.page.mouse.move(px, py)
      if (t >= 1) break
      await wait(8)
    }
    this.cur = { x, y }
  }

  async click() {
    await this.page.evaluate(([a, b]) => (window as any).stage.ripple(a, b), [this.cur.x, this.cur.y])
    await this.page.mouse.down()
    await wait(70)
    await this.page.mouse.up()
  }

  async drag(toX: number, toY: number, ms = 1300) {
    await this.page.evaluate(([a, b]) => (window as any).stage.ripple(a, b), [this.cur.x, this.cur.y])
    await this.page.mouse.down()
    await wait(140)
    await this.move(this.cur.x + 14, this.cur.y + 10, 160)
    await this.move(toX, toY, ms)
    await wait(220)
    await this.page.mouse.up()
  }

  async glow(selector: string | null) {
    const b = selector ? await this.box(selector) : null
    await this.page.evaluate((x) => (window as any).stage.glow(x), b)
  }

  term(show: boolean) { return this.page.evaluate((s) => (window as any).stage.term(s), show) }

  /** Type a command at the prompt, then run the real CLI and print its lines as they come. */
  async run(cmd: string, args: string[], opts: { onLine?: (line: string) => void } = {}) {
    for (let i = 1; i <= cmd.length; i++) {
      await this.page.evaluate((s) => (window as any).stage.render(s), cmd.slice(0, i))
      await wait(22 + Math.random() * 26 + (cmd[i - 1] === ' ' ? 30 : 0))
    }
    await wait(320)
    await this.page.evaluate((c) => (window as any).stage.typed(c), cmd)
    return new Promise<number>((resolve, reject) => {
      // --home and --url pin the throwaway home and server (never ~/.mifal or the real service); they are not shown
      const child = spawn('uv', ['run', '--project', SERVER, '--quiet', 'mifal', ...args, '--home', HOME, '--url', BASE_URL], {
        cwd: REPO_DIR, env: { ...process.env, MIFAL_HOME: HOME, NO_COLOR: '1', COLUMNS: '76' }, stdio: ['ignore', 'pipe', 'pipe'],
      })
      let buf = ''
      const onData = (d: Buffer) => {
        buf += d.toString()
        const parts = buf.split('\n')
        buf = parts.pop() ?? ''
        for (const line of parts) {
          if (!line.trim()) continue
          console.log(`  | ${line}`)
          void this.page.evaluate((l) => (window as any).stage.line(l), line)
          opts.onLine?.(line)
        }
      }
      child.stdout.on('data', onData)
      child.stderr.on('data', onData)
      child.on('error', reject)
      child.on('close', (code) => {
        if (buf.trim()) void this.page.evaluate((l) => (window as any).stage.line(l), buf)
        resolve(code ?? 1)
      })
    })
  }
}

// ---- the film ------------------------------------------------------------------------------------------------------

async function main() {
  seed()
  const port = await freePort()
  const base = `http://127.0.0.1:${port}`
  BASE_URL = base
  const api = `${base}/api/repos/${REPO}`
  let server: ChildProcess | undefined
  try {
    server = await startServer(port)
    const post = async (p: string, data: unknown) => {
      const res = await fetch(`${api}${p}`, { method: 'POST', headers: { 'content-type': 'application/json', origin: base }, body: JSON.stringify(data) })
      if (!res.ok) throw new Error(`POST ${p}: ${res.status} ${await res.text()}`)
    }
    // five runs at once; and the CLI finds this server through the saved port, so the commands on screen run as typed
    const settings = (await (await fetch(`${base}/api/settings`)).json()) as Record<string, unknown>
    const put = await fetch(`${base}/api/settings`, { method: 'PUT', headers: { 'content-type': 'application/json', origin: base }, body: JSON.stringify({ ...settings, max_concurrent_total: 5, port }) })
    if (!put.ok) throw new Error(`PUT /api/settings: ${put.status} ${await put.text()}`)
    const created = await fetch(`${api}/issues`, { method: 'POST', headers: { 'content-type': 'application/json', origin: base }, body: JSON.stringify({ title: HERO_TITLE, body: HERO_BODY }) })
    if (!created.ok) throw new Error(`POST /issues: ${created.status} ${await created.text()}`)
    const heroNumber = ((await created.json()) as { number?: number }).number
    if (heroNumber !== HERO) throw new Error(`the hero issue is #${heroNumber}, not #${HERO}: the fake agent's pacing rules name #${HERO}`)
    await until('the triage suggestion for the hero', async () => {
      const t = (await (await fetch(`${api}/triage`)).json()) as { items?: { number: number; suggestion?: unknown }[] }
      return t.items?.some((i) => i.number === HERO && i.suggestion)
    }, 60_000)
    const board = async (): Promise<Board> => (await fetch(`${api}/workflows/default/board`)).json() as Promise<Board>
    const card = async (n: number) => (await board()).cards.find((c) => c.number === n)

    // the board around the hero: two finished, three running all along, a few waiting in the Backlog
    for (const n of [6, 9, 10, 11, 12]) {
      await until(`#${n} in the Backlog`, async () => {
        await post(`/issues/${n}/move`, { to: 'backlog', workflow: 'default' })
        return (await board()).cards.some((c) => c.number === n)
      }, 60_000)
    }
    for (const n of [4, 5]) await post(`/issues/${n}/move`, { to: 'ready', workflow: 'default' })
    await until('#4 and #5 to finish', async () => {
      const b = await board()
      return [4, 5].every((n) => { const c = b.cards.find((x) => x.number === n); return c?.run && !['running', 'queued'].includes(c.run.status ?? '') })
    })
    for (const n of [2, 3, 7]) await post(`/issues/${n}/move`, { to: 'ready', workflow: 'default' })
    await until('#2, #3 and #7 to run', async () => {
      const b = await board()
      return [2, 3, 7].every((n) => b.cards.find((x) => x.number === n)?.run?.status === 'running')
    })

    const browser = await chromium.launch()
    try {
      const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: DSF, colorScheme: THEME })
      await ctx.addInitScript(`try { localStorage.setItem('mifal:verify-banner-dismissed:${REPO}', '1'); localStorage.setItem('mifal.design.tour', 'done') } catch {}`)
      await ctx.route('**/api/update', (route) => route.fulfill({ json: { status: 'current' } }))
      const page = await ctx.newPage()
      await page.setContent(stageHtml(base + BOARD))
      const app = () => page.frames().find((f) => f.url().startsWith(base))!
      await until('the app frame', async () => !!app())
      await app().locator('[data-testid="card-2"]').waitFor({ state: 'visible', timeout: 30_000 })
      await app().evaluate(() => document.fonts.ready)
      await wait(1200)
      for (const bad of [os.homedir(), os.userInfo().username, '/Users/', 'barakbl']) {
        const text = await app().locator('body').innerText()
        if (bad && bad.length > 3 && text.includes(bad)) throw new Error(`the app shows "${bad}"; refusing to film it`)
      }

      const d = new Director(page, app)
      await page.evaluate(([x, y]) => (window as any).stage.cursor(x, y), [d.cur.x, d.cur.y])
      const rec = new Recorder(await ctx.newCDPSession(page))
      await rec.start()

      // 1. the board, alive
      rec.scene('board')
      await d.caption('Your GitHub issues. <em>One board.</em>')
      await wait(2200)

      // 2. triage from the terminal: the card lands in the Backlog
      rec.scene('triage')
      await d.caption('Triage from the <em>terminal</em>…')
      await d.term(true)
      await page.evaluate(() => (window as any).stage.clear())
      await wait(500)
      const listed = await d.run('mifal triage list', ['triage', 'list'])
      if (listed !== 0) throw new Error(`mifal triage list exited ${listed}`)
      await wait(1300)
      const code = await d.run(`mifal triage set ${HERO} --board default --priority high`, ['triage', 'set', String(HERO), '--board', 'default', '--priority', 'high'])
      if (code !== 0) throw new Error(`mifal triage set exited ${code}`)
      await until(`#${HERO} on the board`, async () => (await app().locator(`[data-testid="card-${HERO}"]`).count()) > 0, 20_000)
      await wait(500)
      await d.glow(`[data-testid="card-${HERO}"]`)
      await wait(1300)
      await d.glow(null)

      // 3. drag it to Ready in the UI
      rec.scene('drag')
      await d.term(false)
      await d.caption('…or the board. <em>Drag it to Ready.</em>')
      const from = await d.box(`[data-testid="card-${HERO}"]`)
      const ready = await d.box('[data-testid="column-ready"]')
      await d.camera((from.x + ready.x + ready.w) / 2, from.y + 120, 1.45)
      const from2 = await d.box(`[data-testid="card-${HERO}"]`)
      const ready2 = await d.box('[data-testid="column-ready"]')
      await d.move(from2.x + from2.w * 0.5, from2.y + Math.min(26, from2.h / 2), 900)
      await wait(250)
      await d.drag(ready2.x + ready2.w / 2, ready2.y + 90)
      await until(`#${HERO} to start`, async () => ['running', 'queued'].includes((await card(HERO))?.run?.status ?? ''), 20_000)
      await wait(900)

      // 4. open the run, then watch it live from the CLI while the run view fills in beside it
      rec.scene('watch')
      await d.camera(W / 2, H / 2, 1, 900)
      const h = await d.box(`[data-testid="card-${HERO}"]`)
      await d.move(h.x + h.w * 0.45, h.y + Math.min(24, h.h / 2), 800)
      await wait(150)
      await d.click()
      await app().getByRole('button', { name: 'Close run view' }).waitFor({ state: 'visible', timeout: 15_000 })
      await wait(500)
      await d.move(W * 0.5, H * 0.42, 700)
      await d.camera(W * 0.8, H * 0.5, 1.1, 900)
      await d.caption('Agents plan, code and review it. <em>Checks prove it.</em>')
      await d.term(true)
      await page.evaluate(() => (window as any).stage.clear())
      await wait(350)
      let lines = 0
      const watched = await d.run(`mifal issue watch ${HERO}`, ['issue', 'watch', String(HERO)], {
        onLine: () => {
          lines++
          if (lines === 7) void d.caption('Follow every step live, <em>from the terminal.</em>')
        },
      })
      if (watched !== 0) throw new Error(`mifal issue watch exited ${watched}`)
      await wait(900)

      // 5. a verified pull request
      rec.scene('pr')
      await d.term(false)
      await wait(300)
      const sheet = d.world(await d.box('[role="dialog"]'))
      await d.camera(sheet.x + sheet.w * 0.42, sheet.y + 150, 1.55, 1000)
      await d.caption('A pull request, <em>verified.</em>')
      const pr = await d.box('[role="dialog"] a:has-text("PR #")')
      await d.move(pr.x + pr.w * 0.55, pr.y + pr.h * 0.6, 900)
      await wait(2200)

      // 6. the merge line lands it (drawn over the board: fake mode runs no merge stage, as in the merge screenshot)
      rec.scene('merge')
      let phase = 0
      await page.route(`**/api/repos/${REPO}/workflows/default/board`, async (route) => {
        try {
          const res = await route.fetch()
          const b = (await res.json()) as Board
          const done = b.columns.find((col) => col.kind === 'done')?.id ?? 'done'
          const hero = b.cards.find((x) => x.number === HERO)
          if (hero) {
            const started = new Date(Date.now() - 20_000).toISOString()
            const steps = [
              { merge_state: 'merging', merge_step: 'rebase', merge_detail: 'Rebasing on main', merge_group: 'line' },
              { merge_state: 'merging', merge_step: 'tests', merge_detail: 'Running the tests on the rebased branch', merge_group: 'line' },
              { merge_state: 'merging', merge_step: 'ci', merge_detail: 'Waiting for CI: test', merge_group: 'line' },
              { merge_state: 'merged', merge_step: null, merge_detail: 'Merged', merge_group: 'merged' },
            ][Math.min(phase, 3)]
            Object.assign(hero, { column: done, run: phase >= 3 ? hero.run : null, merge_step_started_at: started, merge_line_pos: phase >= 3 ? null : 1 }, steps)
            b.merge_enabled = true
            b.merge_turn_seconds = [540, 600, 660, 600]
            for (const n of [4, 5]) {
              const c = b.cards.find((x) => x.number === n)
              if (c) Object.assign(c, { column: done, run: c.run, merge_state: 'merged', merge_step: null, merge_detail: 'Merged', merge_group: 'merged', merge_line_pos: null })
            }
          }
          await route.fulfill({ response: res, json: b })
        } catch { /* the page closed */ }
      })
      const refetch = () => app().evaluate(() => {
        // the app keeps the board fresh over SSE; nothing moves server-side here, so ask its QueryClient directly
        const root = document.getElementById('root') as any
        const key = Object.keys(root).find((k) => k.startsWith('__reactContainer$'))
        const stack = [key ? root[key] : null]
        const seen = new Set()
        while (stack.length) {
          const f = stack.pop()
          if (!f || seen.has(f)) continue
          seen.add(f)
          const client = f.memoizedProps?.client
          if (client && typeof client.invalidateQueries === 'function') { void client.invalidateQueries(); return true }
          stack.push(f.child, f.sibling)
        }
        return false
      })
      await d.camera(W / 2, H / 2, 1, 900)
      const x = await d.box('[aria-label="Close run view"]')
      await d.move(x.x + x.w / 2, x.y + x.h / 2, 800)
      await wait(150)
      await d.click()
      await wait(500)
      if (!(await refetch())) throw new Error('could not reach the app\'s QueryClient to refresh the board')
      await d.caption('The merge line <em>lands it.</em>')
      await wait(700)
      await app().locator(`[data-testid="card-${HERO}"]`).evaluate((el) => el.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' }))
      await d.move(W * 0.97, H * 0.9, 900)
      await wait(400)
      const col = await d.box('[data-testid="column-done"]')
      await d.camera(col.x + col.w / 2, col.y + 170, 1.6)
      for (phase = 1; phase <= 3; phase++) {
        await wait(1300)
        await refetch()
      }
      await wait(700)
      await d.glow(`[data-testid="card-${HERO}"]`)
      await wait(1500)
      await d.glow(null)

      // 7. the end card
      rec.scene('end')
      await d.caption(null)
      await page.evaluate(() => (window as any).stage.end(true))
      await wait(3600)
      await rec.stop()
      await ctx.close()
      encode(rec)
    } finally {
      await browser.close()
    }
  } finally {
    stopServer(server)
    fs.rmSync(ROOT, { recursive: true, force: true })
  }
}

main().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
