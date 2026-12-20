// The homepage films' shared rig (docs/site.md): a stage with a browser window, a cursor, a camera and captions;
// a recorder that takes Chrome's screencast at 2x; and the encoder that makes the master, the web files, a poster and
// the chapters. The scripts that use it: e2e/site-hero.ts (the hero film).
import fs from 'node:fs'
import net from 'node:net'
import path from 'node:path'
import { execFileSync, spawn, type ChildProcess } from 'node:child_process'
import type { CDPSession, Frame, Page } from '@playwright/test'

// the stage: 1440 x 810 CSS px filmed at 2x = 2880 x 1620
export const W = 1440
export const H = 810
export const DSF = 2
// the browser window on the stage, and the page inside it (drawn at its own width, scaled down to fit). With captions
// the window leaves a band above it for them, so they never cover the page.
export const BAR = 38
export const APP_W = 1720
export function windowBox(captions: boolean) {
  const y = captions ? 86 : 40
  const browser = { x: 40, y, w: W - 80, h: H - y - 30 }
  const scale = browser.w / APP_W
  return { browser, scale, appH: Math.round((browser.h - BAR) / scale) }
}

export interface Options { theme: 'dark' | 'light'; captions: boolean; keepFrames: boolean; out: string }

export function parseOptions(argv: string[], defaultOut: string): Options {
  const valueAfter = (name: string) => { const i = argv.indexOf(name); return i >= 0 ? argv[i + 1] : undefined }
  const theme = (valueAfter('--theme') ?? 'dark') as Options['theme']
  if (!['dark', 'light'].includes(theme)) throw new Error(`--theme is dark or light, not ${theme}`)
  const positional = argv.filter((a, i) => !a.startsWith('--') && argv[i - 1] !== '--theme')
  return { theme, captions: !argv.includes('--no-captions'), keepFrames: argv.includes('--keep-frames'), out: path.resolve(positional[0] ?? defaultOut) }
}

export const wait = (ms: number) => new Promise((r) => setTimeout(r, ms))

export async function until<T>(what: string, fn: () => Promise<T | false | null | undefined>, timeoutMs = 120_000): Promise<T> {
  const deadline = Date.now() + timeoutMs
  for (;;) {
    const v = await fn().catch(() => false)
    if (v) return v
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}`)
    await wait(250)
  }
}

export function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const s = net.createServer()
    s.once('error', reject)
    s.listen(0, '127.0.0.1', () => {
      const { port } = s.address() as net.AddressInfo
      s.close(() => resolve(port))
    })
  })
}

export function git(cwd: string, ...args: string[]) {
  execFileSync('git', args, {
    cwd, stdio: 'ignore',
    env: { ...process.env, GIT_AUTHOR_NAME: 'demo', GIT_AUTHOR_EMAIL: 'demo@example.invalid', GIT_COMMITTER_NAME: 'demo', GIT_COMMITTER_EMAIL: 'demo@example.invalid' },
  })
}

/** mifal in fake mode on a throwaway home: fake GitHub, fake agents from `agent`, no network, no cost. */
export async function startMifal(o: { server: string; webDist: string; home: string; agent: string; root: string; port: number }): Promise<ChildProcess> {
  const child = spawn('uv', ['run', 'mifal', 'ui', '--home', o.home, '--no-open', '--port', String(o.port)], {
    cwd: o.server, stdio: 'ignore', detached: true,
    env: {
      ...process.env, MIFAL_WEB_DIST: o.webDist, MIFAL_FAKE: '1', MIFAL_HOME: o.home, MIFAL_FAKE_AGENT: o.agent, MIFAL_POLL_INTERVAL_S: '1',
      MIFAL_CLAUDE_DIR: path.join(o.root, 'claude'), MIFAL_BRAIN_DIR: path.join(o.root, 'brain'),
    },
  })
  child.unref()
  await until('the server', async () => (await fetch(`http://127.0.0.1:${o.port}/api/health`)).ok)
  return child
}

export function stopProcess(child: ChildProcess | undefined) {
  if (!child?.pid) return
  try { process.kill(-child.pid, 'SIGTERM') } catch { /* already gone */ }
}

// ---- the stage -----------------------------------------------------------------------------------------------------

export const MARK = '<svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="var(--brand)"/><path d="M7 23V13.5c0-1.4 1-2.5 2.4-2.5s2.1 1 2.1 2.2V23m0-9.8c0-1.3 1.1-2.2 2.5-2.2s2.5.9 2.5 2.2V23m0-9.8c0-1.3 1.1-2.2 2.5-2.2 1.4 0 2.5.9 2.5 2.2V23" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>'

export function stageHtml(o: Options, appUrl: string, address: string) {
  const dark = o.theme === 'dark'
  const { browser: BROWSER, scale: APP_SCALE, appH: APP_H } = windowBox(o.captions)
  return `<!doctype html><html><head><meta charset="utf-8"><style>
:root { --brand: oklch(0.55 0.2 275); --ink: ${dark ? '#f4f5f7' : '#14151a'}; --muted: ${dark ? '#9aa0ad' : '#5b6170'};
  --win: ${dark ? '#121318' : '#ffffff'}; --bar: ${dark ? '#1b1c22' : '#eef0f3'}; --line: ${dark ? 'rgba(255,255,255,.09)' : 'rgba(10,12,20,.10)'}; }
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
  background: ${dark ? 'rgba(255,255,255,.05)' : 'rgba(0,0,0,.04)'}; padding: 5px 90px; border-radius: 7px; white-space: nowrap; transition: opacity .3s; }
.addr svg { width: 14px; height: 14px; }
#browser { left: ${BROWSER.x}px; top: ${BROWSER.y}px; width: ${BROWSER.w}px; height: ${BROWSER.h}px; }
.view { position: absolute; top: ${BAR}px; left: 0; width: ${APP_W}px; height: ${APP_H}px; border: 0; transform: scale(${APP_SCALE}); transform-origin: 0 0;
  transition: opacity .45s; background: var(--win); }
.view.off { opacity: 0; pointer-events: none; }
#caption { position: absolute; z-index: 25; top: 20px; left: 50%; font-size: 27px; font-weight: 650; letter-spacing: -.015em; white-space: nowrap;
  padding: 9px 26px 11px; border-radius: 999px; background: ${dark ? 'rgba(12,13,18,.78)' : 'rgba(255,255,255,.84)'};
  backdrop-filter: blur(14px) saturate(1.4); box-shadow: 0 10px 30px rgba(0,0,0,${dark ? '.35' : '.14'}), 0 0 0 1px var(--line);
  opacity: 0; transform: translate(-50%, 8px); transition: opacity .45s, transform .45s; }
#caption.show { opacity: 1; transform: translate(-50%, 0); }
#caption em { font-style: normal; color: ${dark ? 'oklch(0.78 0.13 275)' : 'oklch(0.5 0.2 275)'}; }
#badge { position: absolute; z-index: 24; top: ${BROWSER.y + BAR + 14}px; right: ${W - BROWSER.x - BROWSER.w + 16}px; display: flex; align-items: center; gap: 8px;
  font-size: 14px; font-weight: 650; padding: 7px 14px; border-radius: 999px; color: #fff; background: oklch(0.5 0.2 275 / .92);
  box-shadow: 0 8px 24px rgba(0,0,0,.3); opacity: 0; transform: translateY(-6px); transition: opacity .35s, transform .35s; }
#badge.show { opacity: 1; transform: none; }
#badge svg { width: 15px; height: 15px; }
#cursor { position: absolute; left: 0; top: 0; width: 30px; height: 30px; z-index: 20; pointer-events: none; transform: translate(-100px, -100px);
  filter: drop-shadow(0 3px 5px rgba(0,0,0,.35)); }
#ripple { position: absolute; z-index: 19; width: 44px; height: 44px; margin: -22px 0 0 -22px; border-radius: 50%; pointer-events: none;
  border: 3px solid oklch(0.7 0.17 275); opacity: 0; }
#ripple.go { animation: ripple .55s ease-out; }
@keyframes ripple { from { opacity: .9; transform: scale(.3); } to { opacity: 0; transform: scale(1.5); } }
#glow { position: absolute; z-index: 18; border-radius: 12px; pointer-events: none; opacity: 0;
  box-shadow: 0 0 0 3px oklch(0.7 0.17 275), 0 0 30px 6px oklch(0.6 0.2 275 / .55); transition: opacity .4s; }
#glow.show { opacity: 1; }
#cut { position: absolute; inset: 0; z-index: 26; pointer-events: none; background: ${dark ? '#0a0b0f' : '#f5f6f9'}; opacity: 0; }
#cut.flash { animation: cut .5s ease-out; }
@keyframes cut { from { opacity: .55; } to { opacity: 0; } }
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
<div id="camera">
  <div class="win" id="browser">
    <div class="bar"><div class="dots"><i></i><i></i><i></i></div>
      <div class="addr" id="addr"><svg viewBox="0 0 32 32" id="addr-icon">${MARK.replace(/^<svg[^>]*>|<\/svg>$/g, '')}</svg><span id="addr-text">${address}</span></div></div>
    <iframe class="view" id="view" src="${appUrl}"></iframe>
    <iframe class="view off" id="view2"></iframe>
  </div>
</div>
<div id="badge"></div>
<div id="caption"></div>
<div id="glow"></div>
<div id="cut"></div>
<div id="ripple"></div>
<svg id="cursor" viewBox="0 0 28 28"><path d="M6 3.5v19.2l4.6-4.4 3.1 7.2 3.4-1.5-3.1-7.1 6.4-.3z" fill="#fff" stroke="#111" stroke-width="1.6" stroke-linejoin="round"/></svg>
<div id="end"><div class="logo">${MARK}<span>mifal</span><span class="he" lang="he" dir="rtl">מפעל</span></div>
  <div class="tag">A factory for <b>AI workflows</b> on your GitHub issues.</div>
  <div class="meta">Local · open source · MIT</div></div>
<script>
const $ = (id) => document.getElementById(id)
window.stage = {
  caption(html) {
    const el = $('caption')
    if (!html) { el.classList.remove('show'); return }
    const show = () => { el.innerHTML = html; el.classList.add('show') }
    if (el.classList.contains('show')) { el.classList.remove('show'); setTimeout(show, 420) } else show()
  },
  badge(html) { const b = $('badge'); if (!html) { b.classList.remove('show'); return } b.innerHTML = html; b.classList.add('show') },
  camera(tx, ty, s, ms) { const c = $('camera'); c.style.setProperty('--cam', ms + 'ms'); c.style.transform = 'translate(' + tx + 'px,' + ty + 'px) scale(' + s + ')' },
  cursor(x, y) { $('cursor').style.transform = 'translate(' + (x - 7) + 'px,' + (y - 4) + 'px)' },
  ripple(x, y) { const r = $('ripple'); r.style.left = x + 'px'; r.style.top = y + 'px'; r.classList.remove('go'); void r.offsetWidth; r.classList.add('go') },
  glow(b) { const g = $('glow'); if (!b) { g.classList.remove('show'); return } Object.assign(g.style, { left: b.x - 4 + 'px', top: b.y - 4 + 'px', width: b.w + 8 + 'px', height: b.h + 8 + 'px' }); g.classList.add('show') },
  // the second page (the shipped app): load it, then cross-fade to it and change the address bar
  load2(url) { $('view2').src = url },
  show2(on, address, icon) {
    $('view').classList.toggle('off', on); $('view2').classList.toggle('off', !on)
    $('addr-text').textContent = address; $('addr-icon').style.display = icon ? '' : 'none'
  },
  end(show) { $('end').classList.toggle('show', show) },
  cut() { const c = $('cut'); c.classList.remove('flash'); void c.offsetWidth; c.classList.add('flash') },
}
</script></body></html>`
}

// ---- recording -------------------------------------------------------------------------------------------------------

export class Recorder {
  frames: { file: string; t: number }[] = []
  chapters: { at: number; scene: string }[] = []
  endedAt = 0
  /** seconds taken out of the timeline by pauses (a time-lapse jump), and when the current pause began */
  skipped = 0
  pausedAt = 0
  cdp: CDPSession
  dir: string
  constructor(cdp: CDPSession, dir: string) { this.cdp = cdp; this.dir = dir; fs.mkdirSync(dir, { recursive: true }) }
  now() { return Date.now() / 1000 - this.skipped }
  async start() {
    this.cdp.on('Page.screencastFrame', (f) => {
      this.cdp.send('Page.screencastFrameAck', { sessionId: f.sessionId }).catch(() => {})
      if (this.pausedAt) return
      const file = path.join(this.dir, `f${String(this.frames.length).padStart(6, '0')}.jpg`)
      fs.writeFileSync(file, Buffer.from(f.data, 'base64'))
      this.frames.push({ file, t: (f.metadata.timestamp ?? Date.now() / 1000) - this.skipped })
    })
    await this.cdp.send('Page.startScreencast', { format: 'jpeg', quality: 94, maxWidth: W * DSF, maxHeight: H * DSF, everyNthFrame: 1 })
  }
  /** Stop keeping frames: what happens until `resume` is left out of the film (a time-lapse jump). */
  pause() { if (!this.pausedAt) this.pausedAt = Date.now() / 1000 }
  resume() {
    if (!this.pausedAt) return
    this.skipped += Date.now() / 1000 - this.pausedAt - 0.04 // keep one frame's worth, so the jump is a cut
    this.pausedAt = 0
  }
  scene(name: string) { this.chapters.push({ at: this.now(), scene: name }); console.log(`scene: ${name}`) }
  async stop() {
    this.endedAt = this.now()
    await this.cdp.send('Page.stopScreencast').catch(() => {})
  }
}

/** The ProRes master (2880x1620, for editing), the MP4 and WebM (1920x1080, for the web), a poster and the chapters. */
/** `posterScene`: the poster is a frame from that scene (its start, plus `posterDelay` seconds) instead of the first. */
export function encode(rec: Recorder, o: Options, name: string, scratch: string, posterScene?: string, posterDelay = 0.5) {
  if (rec.frames.length < 2) throw new Error('no frames were recorded')
  const t0 = rec.frames[0].t
  const list = rec.frames.map((f, i) => {
    const next = i + 1 < rec.frames.length ? rec.frames[i + 1].t : rec.endedAt
    return `file '${f.file}'\nduration ${Math.max(next - f.t, 0.001).toFixed(4)}`
  })
  list.push(`file '${rec.frames[rec.frames.length - 1].file}'`)
  const listFile = path.join(scratch, 'frames.txt')
  fs.writeFileSync(listFile, list.join('\n') + '\n')
  fs.mkdirSync(o.out, { recursive: true })
  const base = path.join(o.out, `${name}-${o.theme}${o.captions ? '' : '-clean'}`)
  const input = ['-y', '-hide_banner', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', listFile]
  const run = (what: string, args: string[]) => { console.log(`encoding ${what}`); execFileSync('ffmpeg', [...input, ...args], { stdio: 'inherit' }) }
  run('the master (ProRes 422 HQ, 2880x1620, 60 fps)', ['-vf', 'fps=60,format=yuv422p10le', '-c:v', 'prores_ks', '-profile:v', '3', `${base}-master.mov`])
  run('the MP4 (H.264, 1920x1080, 30 fps)', ['-vf', 'fps=30,scale=1920:1080:flags=lanczos,format=yuv420p', '-c:v', 'libx264', '-preset', 'veryslow', '-crf', '24', '-tune', 'animation', '-movflags', '+faststart', '-an', `${base}.mp4`])
  run('the WebM (VP9, 1920x1080, 30 fps)', ['-vf', 'fps=30,scale=1920:1080:flags=lanczos', '-c:v', 'libvpx-vp9', '-b:v', '0', '-crf', '36', '-row-mt', '1', '-deadline', 'good', '-cpu-used', '2', '-an', `${base}.webm`])
  const at = rec.chapters.find((c) => c.scene === posterScene)?.at
  const posterFrame = at === undefined ? rec.frames[0] : rec.frames.find((f) => f.t >= at + posterDelay) ?? rec.frames[0]
  execFileSync('ffmpeg', ['-y', '-hide_banner', '-loglevel', 'error', '-i', posterFrame.file, '-vf', 'scale=1920:1080:flags=lanczos', '-q:v', '3', `${base}-poster.jpg`])
  const chapters = rec.chapters.map((c) => ({ at: +(c.at - t0).toFixed(2), scene: c.scene }))
  fs.writeFileSync(`${base}-chapters.json`, JSON.stringify({ theme: o.theme, captions: o.captions, duration: +(rec.endedAt - t0).toFixed(2), chapters }, null, 2) + '\n')
  if (o.keepFrames) {
    const keep = `${base}-frames`
    fs.rmSync(keep, { recursive: true, force: true })
    fs.cpSync(rec.frames[0].file.replace(/\/[^/]+$/, ''), keep, { recursive: true })
  }
  for (const f of fs.readdirSync(o.out).filter((f) => f.startsWith(path.basename(base)))) {
    console.log(`  ${path.join(o.out, f)}  ${(fs.statSync(path.join(o.out, f)).size / 1e6).toFixed(1)} MB`)
  }
}

// ---- moving things on the stage ----------------------------------------------------------------------------------------

const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2)

export class Director {
  cur = { x: W * 0.62, y: H * 0.72 }
  cam = { tx: 0, ty: 0, s: 1 }
  page: Page
  frame: () => Frame
  o: Options
  constructor(page: Page, frame: () => Frame, o: Options) { this.page = page; this.frame = frame; this.o = o }

  /** An element of the page in the window, in stage coordinates (the iframe's scale and the camera included). */
  async box(selector: string, which: 'view' | 'view2' = 'view') {
    const r = await this.frame().locator(selector).first().evaluate((el) => {
      const b = el.getBoundingClientRect()
      return { x: b.x, y: b.y, w: b.width, h: b.height }
    })
    const f = await this.page.evaluate((id) => {
      const el = document.getElementById(id) as HTMLIFrameElement
      const b = el.getBoundingClientRect()
      return { x: b.x, y: b.y, s: b.width / el.offsetWidth }
    }, which)
    return { x: f.x + r.x * f.s, y: f.y + r.y * f.s, w: r.w * f.s, h: r.h * f.s }
  }

  /** A box measured on screen, back in unzoomed stage coordinates (what `camera` takes). */
  world(b: { x: number; y: number; w: number; h: number }) {
    const { tx, ty, s } = this.cam
    return { x: (b.x - tx) / s, y: (b.y - ty) / s, w: b.w / s, h: b.h / s }
  }

  caption(html: string | null) {
    return this.o.captions ? this.page.evaluate((h) => (window as any).stage.caption(h), html) : Promise.resolve()
  }

  badge(html: string | null) { return this.page.evaluate((h) => (window as any).stage.badge(h), html) }

  cut() { return this.page.evaluate(() => (window as any).stage.cut()) }

  /** Zoom the camera to `scale`, centred on (fx, fy) in unzoomed stage coordinates, kept inside the stage. */
  async camera(fx: number, fy: number, scale: number, ms = 1100) {
    const tx = Math.min(0, Math.max(W - W * scale, W / 2 - fx * scale))
    const ty = Math.min(0, Math.max(H - H * scale, H / 2 - fy * scale))
    this.cam = { tx, ty, s: scale }
    await this.page.evaluate(([a, b, s, d]) => (window as any).stage.camera(a, b, s, d), [tx, ty, scale, ms])
    await wait(ms + 60)
  }

  /** Zoom on an element of the page (measured now), at `scale`. */
  /** Scroll the page (smoothly, on camera) until the element is in view. */
  async reveal(selector: string, block: 'start' | 'center' = 'center') {
    const el = this.frame().locator(selector).first()
    await el.waitFor({ state: 'visible', timeout: 30_000 })
    const inView = await el.evaluate((e) => { const r = e.getBoundingClientRect(); return r.top >= 60 && r.bottom <= innerHeight - 10 })
    if (inView) return
    await el.evaluate((e, b) => e.scrollIntoView({ behavior: 'smooth', block: b as ScrollLogicalPosition }), block)
    await wait(650)
  }

  async focus(selector: string, scale: number, ms = 1100, dx = 0.5, dy = 0.5) {
    await this.reveal(selector, 'start')
    const b = this.world(await this.box(selector))
    await this.camera(b.x + b.w * dx, b.y + b.h * dy, scale, ms)
  }

  /** Glide the cursor (and the real mouse, for hover and drag) along a slight arc. */
  async move(x: number, y: number, ms = 640) {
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

  /** Move to an element (where in it: fractions of its box) and click it. */
  async clickOn(selector: string, o: { ms?: number; fx?: number; fy?: number; which?: 'view' | 'view2' } = {}) {
    const el = this.frame().locator(selector).first()
    await el.waitFor({ state: 'visible', timeout: 30_000 })
    // in view means the element itself is on top at its centre (a scroll panel can clip what the viewport shows)
    const onTop = () => el.evaluate((e) => {
      const r = e.getBoundingClientRect()
      const at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)
      return !!at && (at === e || e.contains(at))
    })
    if (!(await onTop())) {
      await el.evaluate((e) => e.scrollIntoView({ behavior: 'smooth', block: 'center' }))
      await wait(550)
    }
    const at = async () => { const b = await this.box(selector, o.which); return { x: b.x + b.w * (o.fx ?? 0.5), y: b.y + b.h * (o.fy ?? 0.5) } }
    let p = await at()
    await this.move(p.x, p.y, o.ms ?? 680)
    // a live page can move the element during the glide (a board card changing places): follow it before the click
    for (let i = 0; i < 3; i++) {
      p = await at()
      if (Math.hypot(p.x - this.cur.x, p.y - this.cur.y) < 4) break
      await this.move(p.x, p.y, 200)
    }
    await wait(140)
    await this.click()
  }

  async click() {
    await this.page.evaluate(([a, b]) => (window as any).stage.ripple(a, b), [this.cur.x, this.cur.y])
    await this.page.mouse.down()
    await wait(70)
    await this.page.mouse.up()
  }

  /** Type into the focused field like a person: an uneven pace, a little longer after a space or a comma. */
  async type(text: string, cps = 22) {
    for (const ch of text) {
      await this.page.keyboard.type(ch)
      await wait(1000 / cps * (0.6 + Math.random() * 0.8) + (ch === ' ' ? 25 : ch === ',' || ch === '.' ? 90 : 0))
    }
  }

  async glow(selector: string | null, which: 'view' | 'view2' = 'view') {
    const b = selector ? await this.box(selector, which) : null
    await this.page.evaluate((x) => (window as any).stage.glow(x), b)
  }
}

/** Never film the person's own machine: no home folder, user name or real GitHub login on screen. */
export async function refusePrivate(frame: Frame, extra: string[] = []) {
  const os = await import('node:os')
  const text = await frame.locator('body').innerText()
  for (const bad of [os.homedir(), os.userInfo().username, '/Users/', ...extra]) {
    if (bad && bad.length > 3 && text.includes(bad)) throw new Error(`the page shows "${bad}"; refusing to film it`)
  }
}
