// The audit's output: `report.json`, `areas.md` and the contact sheet (every screenshot on one page, grouped by area
// and route, light and dark side by side per size). All paths are relative so the folder opens from an artifact.
import fs from 'node:fs'
import path from 'node:path'
import { SIZES, THEMES, failuresByArea, type Judged, type Result } from './phone-audit-rules'

/** `PHONE_AUDIT_OUT` (`mifal phone-audit --out`): a run's shots go to its own folder, not to the git-ignored default. */
export const PHONE_DIR = process.env.PHONE_AUDIT_OUT ?? path.join(path.dirname(new URL(import.meta.url).pathname), '__phone__')
export const RESULTS_DIR = path.join(PHONE_DIR, 'results')

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

export function readResults(dir = RESULTS_DIR): Result[] {
  if (!fs.existsSync(dir)) return []
  return fs.readdirSync(dir).filter((f) => f.endsWith('.json')).flatMap((f) => JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')) as Result[])
}

export function readSeedNotes(dir = PHONE_DIR): string[] {
  try { return (JSON.parse(fs.readFileSync(path.join(dir, 'seed.json'), 'utf8')) as { notes?: string[] }).notes ?? [] } catch { return [] }
}

export function contactSheet(results: Result[], judged: Judged | null, notes: string[] = []): string {
  const areas = [...new Set(results.map((r) => r.area))].sort()
  const body = areas.map((area) => {
    const routes = [...new Set(results.filter((r) => r.area === area).map((r) => r.route))]
    return `<h2 id="${esc(area)}">${esc(area)}</h2>` + routes.map((route) => {
      const rows = SIZES.filter((s) => results.some((x) => x.route === route && x.size === s.name)).map((s) => {
        const cells = THEMES.map((t) => {
          const r = results.find((x) => x.route === route && x.size === s.name && x.theme === t)
          if (!r) return '<td class="missing">not visited</td>'
          const bad = r.violations.length
          return `<td class="${bad ? 'bad' : 'ok'}"><a href="${esc(r.screenshot)}"><img loading="lazy" src="${esc(r.screenshot)}" alt="${esc(route)} ${s.name} ${t}"></a>` +
            (r.opens ?? []).map((o) => `<a class="open" href="${esc(o.screenshot)}" title="${esc(o.label)}"><img loading="lazy" src="${esc(o.screenshot)}" alt="${esc(`${route} ${s.name} ${t}: ${o.label}`)}"><small>${esc(o.label)}</small></a>`).join('') +
            `<ul>${r.violations.map((v) => `<li><b>${esc(v.rule)}</b> ${esc(v.detail)}</li>`).join('') || '<li class="pass">pass</li>'}</ul></td>`
        }).join('')
        return `<tr><th>${s.width} px</th>${cells}</tr>`
      }).join('')
      return `<section><h3>${esc(route)}</h3><table><tr><th></th><th>light</th><th>dark</th></tr>${rows}</table></section>`
    }).join('')
  }).join('')
  const head = judged
    ? `<p><b>${judged.failures.length}</b> new failures, <b>${judged.known.length}</b> known, <b>${judged.stale.length}</b> stale known entries.</p>`
    : '<p>Report only: no known-failures list applied.</p>'
  const seedHtml = notes.length ? `<p class="seed"><b>The seed was thin:</b></p><ul>${notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : ''
  return `<!doctype html><meta charset="utf-8"><title>Phone audit</title>
<style>body{font:14px system-ui;margin:1rem;background:#fafafa;color:#111}table{border-collapse:collapse;margin-bottom:2rem}td,th{vertical-align:top;padding:4px;border:1px solid #ddd}
td img{max-height:520px;max-width:360px;display:block}td.bad{background:#fee}td.ok{background:#efe}a.open{display:inline-block;margin:4px 4px 0 0;font-size:11px}a.open img{max-height:200px;max-width:150px}ul{font-size:12px;padding-left:1rem;max-width:360px}.pass{color:#060;list-style:none;margin-left:-1rem}nav a{margin-right:1rem}</style>
<h1>Phone audit</h1>${head}${seedHtml}<nav>${areas.map((a) => `<a href="#${esc(a)}">${esc(a)}</a>`).join('')}</nav>${body}`
}

export function writeReport(results: Result[], judged: Judged | null, dir = PHONE_DIR, notes: string[] = []): void {
  fs.mkdirSync(dir, { recursive: true })
  const byArea = failuresByArea(results)
  fs.writeFileSync(path.join(dir, 'report.json'), JSON.stringify({ generated: new Date().toISOString(), results, byArea, judged, seedNotes: notes }, null, 2))
  fs.writeFileSync(path.join(dir, 'contact-sheet.html'), contactSheet(results, judged, notes))
  const lines = ['| area | violations |', '|---|---|', ...Object.entries(byArea).sort().map(([a, n]) => `| ${a} | ${n} |`)]
  fs.writeFileSync(path.join(dir, 'areas.md'), lines.join('\n') + '\n')
}
