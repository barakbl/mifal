// What the hero film shows (e2e/site-hero.ts): Fern & Co's storefront repo, its issues, the brain's notes and the fake
// agents' answers. Everything is invented. The Sales report the design studio builds is the page in ./storefront.
import fs from 'node:fs'
import path from 'node:path'

export const OWNER = 'acme'
export const NAME = 'storefront'
export const SLUG = `${OWNER}/${NAME}`
export const STUDIO = 'studio' // the design board's workflow id

export const TICKET = {
  title: 'Sales report page',
  summary: 'A page where the team sees how the shop sells, by month and by region.',
}

/** The repo on disk: a small Vite shop, with scripts the checks can run (they all pass). */
export function writeRepo(dir: string) {
  const files: Record<string, string> = {
    'README.md': '# Fern & Co storefront\n\nThe online shop of Fern & Co: plants, pots and care.\n\n```\nnpm install\nnpm run dev\n```\n',
    'package.json': JSON.stringify({
      name: 'storefront', version: '1.8.0', private: true, type: 'module',
      scripts: { dev: 'vite', build: 'node scripts/ok.mjs build', test: 'node scripts/ok.mjs test', lint: 'node scripts/ok.mjs lint' },
      devDependencies: { vite: '^6.0.0' },
    }, null, 2) + '\n',
    'scripts/ok.mjs': "console.log(`${process.argv[2]}: ok`)\n",
    'index.html': '<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>Fern & Co</title></head>\n<body><div id="app"></div><script type="module" src="/src/main.js"></script></body></html>\n',
    'src/main.js': "import { renderShop } from './shop.js'\n\nrenderShop(document.getElementById('app'))\n",
    'src/shop.js': "export function renderShop(el) {\n  el.textContent = 'Fern & Co'\n}\n",
    '.gitignore': 'node_modules/\ndist/\n.mifal/runtime/\n.mifal/mifal.db*\n',
  }
  for (const [rel, text] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(dir, rel)), { recursive: true })
    fs.writeFileSync(path.join(dir, rel), text)
  }
}

/** The shop's open issues, already on GitHub: they fill the Triage page and, moved to Ready, keep the board busy. */
export const ISSUES: [string, string, string[]][] = [
  ['Gift cards at checkout', 'Sell gift cards of $25, $50 and $100 and accept them at checkout.', ['enhancement']],
  ['Postcode lookup fails for PO boxes', 'Checkout rejects PO box postcodes as invalid.', ['bug']],
  ['Email when a plant is back in stock', 'Let people leave an email on a sold-out plant.', ['enhancement']],
  ['Speed up the product grid', 'The grid takes 3 s on a phone with 200 products.', ['performance']],
  ['Care guide on every plant page', 'Light, water and repotting tips per plant.', ['content']],
  ['Monthly plant box subscription', 'A box of three plants a month, paused or skipped any time.', ['enhancement']],
  ['Wishlist across devices', 'The wishlist lives in localStorage; keep it with the account.', ['enhancement']],
  ['Dark mode for the shop', 'Follow the system theme.', ['ui']],
]

/** The fake GitHub's state, written before the repo is added. */
export function writeFakeGithub(repoDir: string) {
  const t = Date.now() - 6 * 24 * 3600 * 1000
  const authors = ['maya', 'noam', 'dana', 'sam']
  const issues = ISSUES.map(([title, body, labels], i) => {
    const ts = new Date(t + i * 7 * 3600 * 1000).toISOString()
    return {
      number: i + 1, title, body, state: 'open', url: `https://github.com/${SLUG}/issues/${i + 1}`,
      author: authors[i % authors.length], labels, assignees: [], comments_count: 0, created_at: ts, updated_at: ts, comments: [],
    }
  })
  const state = {
    repo: { owner: OWNER, name: NAME, default_branch: 'main', viewer_login: 'mifal-bot', url: `https://github.com/${SLUG}` },
    issues, labels: {}, prs: [], reviews: {}, review_comments: {}, next_id: 1000, calls: [], blocked_by: {},
  }
  const file = path.join(repoDir, '.mifal', 'runtime', 'fake-github.json')
  fs.mkdirSync(path.dirname(file), { recursive: true })
  fs.writeFileSync(file, JSON.stringify(state, null, 2))
}

/** Close an issue in the fake GitHub (the next sync sees it). */
export function closeIssue(repoDir: string, n: number) {
  const file = path.join(repoDir, '.mifal', 'runtime', 'fake-github.json')
  const s = JSON.parse(fs.readFileSync(file, 'utf-8')) as { issues: { number: number; state: string }[] }
  const issue = s.issues.find((i) => i.number === n)
  if (issue) issue.state = 'closed'
  fs.writeFileSync(file, JSON.stringify(s, null, 2))
}

// ---- the brain -------------------------------------------------------------------------------------------------------

interface Note { path: string; type: string; title: string; body: string; why?: string; solves?: string; team?: boolean }
const day = (n: number) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10)

/** What earlier runs already taught the brain (merged). */
export const KNOWN: Note[] = [
  { path: 'conventions/prices-are-integer-cents.md', type: 'convention', title: 'Prices are integer cents', body: 'Every price in the API and the cart is an integer number of cents. Format only at the edge.', team: true },
  { path: 'gotchas/vite-preview-needs-a-build.md', type: 'gotcha', title: 'vite preview needs a build first', body: '`npm run preview` serves dist/: run `npm run build` before it, or the page is stale.' },
  { path: 'decisions/no-chart-library.md', type: 'decision', title: 'Draw charts with plain SVG', body: 'The shop ships no chart library: the two charts we have are small SVG components.' },
]

/** What the Sales report work taught it: waiting for the owner's approval. */
export const LEARNED: Note[] = [
  { path: 'conventions/report-numbers-use-tabular-figures.md', type: 'convention', title: 'Report numbers use tabular figures', body: 'Every number in a report sets `font-variant-numeric: tabular-nums`, so columns line up as values change.', why: 'The UI review flagged numbers that jumped while the region filter animated them.', solves: 'Numbers that shift sideways when they change.', team: true },
  { path: 'decisions/the-region-filter-drives-every-number.md', type: 'decision', title: 'The region filter drives every number', body: 'Picking a region changes the headline, the KPIs, the chart and the products table together. No panel keeps its own filter.', why: 'Chosen in the planner chat for the Sales report.', solves: 'Panels that disagree about which region they show.' },
  { path: 'gotchas/sales-months-are-utc.md', type: 'gotcha', title: 'Sales months are counted in UTC', body: 'The orders API stamps orders in UTC; group by month in UTC or late-evening orders land in the wrong month.', why: 'A test of the monthly totals failed by one order at midnight.', solves: 'Monthly totals that are off by a few orders.' },
]

export const NOTE_PATHS = [...KNOWN, ...LEARNED].map((n) => `repos/${SLUG}/${n.path}`)

/** Python run in the server's environment: the brain's merged notes (before the server starts), or the pending ones
(once the work is done, so the Knowledge page shows them only then). */
export function brainSeedScript(which: 'known' | 'learned'): string {
  const note = (n: Note, d: number) => ({
    rel: `repos/${SLUG}/${n.path}`,
    meta: { type: n.type, repos: [SLUG], sources: [], verified: day(d), updated: day(d), team: !!n.team, ...(n.why ? { why: n.why } : {}), ...(n.solves ? { solves: n.solves } : {}) },
    body: `# ${n.title}\n\n${n.body}\n`,
  })
  const known = KNOWN.map((n, i) => note(n, 12 - i * 3))
  const learned = LEARNED.map((n) => note(n, 0))
  if (which === 'known') return `import json
from mifal import brain, brain_index
v = brain.Vault(brain.brain_dir()).ensure()
for n in json.loads(${JSON.stringify(JSON.stringify(known))}):
    f = v.path / n['rel']
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(brain.make_note(n['meta'], n['body']), encoding='utf-8')
v._commit_all('Notes from earlier runs')
brain_index.rebuild(v)
`
  return `import json
from mifal import brain
v = brain.Vault(brain.brain_dir()).ensure()
wt = v.ensure_pending()
for n in json.loads(${JSON.stringify(JSON.stringify(learned))}):
    f = wt / n['rel']
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(brain.make_note(n['meta'], n['body']), encoding='utf-8')
v.commit_pending('What the Sales report work taught')
`
}

// ---- the fake agents -------------------------------------------------------------------------------------------------

const STOREFRONT = path.join(path.dirname(new URL(import.meta.url).pathname), 'storefront')
const read = (f: string) => fs.readFileSync(path.join(STOREFRONT, f), 'utf-8')

/** The demo the design studio builds for one direction: the report page, with the direction's own stylesheet. */
function demoFiles(extraCss: string | null) {
  const kit = '<script src="/api/design-kit/kit.js"></script>\n<script src="data.js"></script>'
  let html = read('index.html').replace('<script src="data.js"></script>', kit)
  if (extraCss) html = html.replace('<link rel="stylesheet" href="report.css">', `<link rel="stylesheet" href="report.css">\n<link rel="stylesheet" href="${extraCss}">`)
  const files = [
    { path: 'index.html', content: html }, { path: 'report.css', content: read('report.css') },
    { path: 'data.js', content: read('data.js') }, { path: 'report.js', content: read('report.js') },
  ]
  if (extraCss) files.push({ path: extraCss, content: read(extraCss) })
  return files
}

const BRIEF = {
  title: 'Sales report',
  goals: ['See how the shop sells at a glance', 'Narrow every number to one region', 'Find the products that carry the season'],
  users: ['The Fern & Co team, weekly', 'Maya, who plans stock for spring'],
  screens: [{ name: 'Sales report', purpose: 'Revenue, orders and the monthly trend against last year, by region, with the top products', states: ['filtered by region', 'loading', 'no sales in range'] }],
  data_shown: ['Revenue, orders, average order, repeat buyers, refunds', 'Revenue by month, 2026 against 2025', 'Revenue by region', 'Top products: units, revenue, monthly units, growth'],
  constraints: ['Works on a phone (360 px) and in dark mode', 'No chart library: plain SVG', 'Numbers use tabular figures'],
  out_of_scope: ['Editing orders', 'Forecasts'],
  open_questions: [],
  has_ui: true,
}

export const DIRECTIONS = [
  { name: 'Greenhouse', direction: 'Calm and botanical: one big revenue number, a large chart with the spring season marked, quiet panels.' },
  { name: 'Night shift', direction: 'A dense dark console: square tiles, the KPIs in a row, the most numbers per screen.' },
  { name: 'Field notes', direction: 'A printed report: ink on white, serif numbers, sections under heavy rules.' },
]

const SPLIT = [
  { key: 't1', title: 'Sales data: the totals, CSV export and the loading state', goal: 'The numbers the report shows, from the orders API, and the page while they load.', acceptance: ['Monthly revenue for this year and last, by region', 'Top products with units, revenue and growth', 'CSV export of the products table', 'Months are grouped in UTC', 'The loading state while the numbers load'], blocked_by: [] },
  { key: 't2', title: 'Sales report page: the headline, KPIs, chart and regions', goal: 'The top of the report, as the design shows it.', acceptance: ['The headline revenue and the change against last year', 'Four KPIs', 'The monthly chart with the spring season and a hover readout', 'The region switch and bars drive every number'], blocked_by: ['t1'] },
  { key: 't3', title: 'Top products table: sort, search and the empty period', goal: 'The table and the states around it.', acceptance: ['Sort by any column', 'Search by product name', 'The empty period with a way back to the last 12 months'], blocked_by: ['t1'] },
]

export function agentScript(design: number) {
  const screen = 'Sales report'
  const layout = [{ screen, surface: 'full-window page', desktop: 'Header with the period, region switch and export; the headline and KPIs side by side; the chart full width; regions and products below, one third and two thirds.', phone: 'One column: header controls stacked, headline, KPIs two by two, chart, regions, products as a list.' }]
  return {
    defaults: { delay_s: 0.4, cost_usd: 0.05, turns: 4 },
    responses: [
      { match: { role: 'triager' }, delay_s: 1.4, structured: { board: STUDIO, reason: 'A new screen people will look at every week: design it first, then build it.', confidence: 0.91, runner_ups: [{ board: 'default', confidence: 0.34 }] } },
      {
        match: { ticket: 'grill-questions' }, delay_s: 2.2, cost_usd: 0.03,
        structured: {
          done: true,
          questions: [
            { text: 'Which numbers should the report lead with?', why: 'The coder needs to know what sits at the top.', options: [{ label: 'Revenue, with orders and average order beside it' }, { label: 'Revenue only' }, { label: 'Every metric we track' }], recommended: { option: 1, why: 'The three numbers the team asks for first.' }, runner_up: { option: 2, why: 'Simpler, but hides order volume.' } },
            { text: 'How should people narrow it down?', why: 'The filters decide what the data needs to carry.', options: [{ label: 'By period and by region' }, { label: 'By period only' }, { label: 'A free-form query builder' }], recommended: { option: 1, why: 'Covers most questions with two controls.' }, runner_up: { option: 2, why: 'Less to build.' } },
          ],
        },
      },
      {
        match: { ticket: 'grill-finish' }, delay_s: 2.4, cost_usd: 0.04,
        structured: {
          summary: 'A sales report led by revenue, orders and the average order, narrowed by period and region.',
          suggestions: ['Compare each month with last year', 'Export the products table as CSV'],
          proposal_draft: {
            title: 'Sales report: revenue by month, region and product',
            summary: 'The team sees how the shop sells at a glance and can narrow every number to one region.',
            acceptance: ['Opens on the last 12 months: revenue, orders, average order, repeat buyers, refunds', 'Monthly revenue against last year, with a readout on hover', 'A region filter that every number and chart follows', 'Top products: sortable, searchable, with a monthly trend', 'Export the products table as CSV', 'Works on a phone and in dark mode'],
            context: 'Orders come from the orders API (amounts in cents, timestamps in UTC). No chart library: plain SVG.',
          },
          brief: BRIEF,
        },
      },
      { match: { node: 'Studio: directions' }, delay_s: 1.2, cost_usd: 0.06, structured: { options: DIRECTIONS } },
      { match: { node: 'Studio: build', prompt: 'Option b of' }, delay_s: 3, cost_usd: 0.58, text: 'Built Night shift.', edits: demoFiles('night.css') },
      { match: { node: 'Studio: build', prompt: 'Option c of' }, delay_s: 3.4, cost_usd: 0.55, text: 'Built Field notes.', edits: demoFiles('ledger.css') },
      { match: { node: 'Studio: build' }, delay_s: 2.6, cost_usd: 0.61, text: 'Built Greenhouse.', edits: demoFiles(null) },
      {
        match: { ticket: String(design), node: 'agent-ux.md' }, delay_s: 2, cost_usd: 0.12,
        structured: { summary: 'One fix for phones.', findings: [
          { severity: 'should_fix', summary: 'On a phone the five region buttons share 328 px, so each tap target is under 44 px.', fix: 'Give the region switch its own full-width row on phones, 36 px tall buttons.', screen, state: 'filtered by region', viewport: '360', theme: 'light', selector: '#region-switch' },
        ] },
      },
      {
        match: { ticket: String(design), node: 'agent-ui.md' }, delay_s: 2.3, cost_usd: 0.11,
        structured: { summary: 'One fix in dark mode.', findings: [
          { severity: 'should_fix', summary: "In dark mode last year's dashed line is too faint against the panel.", fix: 'Lighten the 2025 line in the dark theme.', screen, state: 'filtered by region', viewport: 'desktop', theme: 'dark', selector: '#chart-svg' },
        ] },
      },
      { match: { node: 'Studio: apply' }, delay_s: 1.6, cost_usd: 0.34, text: 'Applied the two changes.', edits: demoFiles(null) },
      {
        match: { node: 'Studio: split' }, delay_s: 2, cost_usd: 0.09,
        structured: { tickets: SPLIT.map((t, i) => ({ ...t, screens: [{ screen, state: '' }, ...[[{ screen, state: 'loading' }], [{ screen, state: 'filtered by region' }], [{ screen, state: 'no sales in range' }]][i]].slice(i === 0 ? 1 : 0), layout, out_of_scope: BRIEF.out_of_scope })) },
      },
      // the build tickets: paced for the camera; the Coder writes the page the film ends on
      // a design ticket's plan needs a Layout section, and names how each screen state is proven (here: stubs, so the
      // Spec review does not wait for screenshot specs the fake Coder cannot run)
      { match: { role: 'planner' }, delay_s: 2.5, cost_usd: 0.21, text: PLAN },
      { match: { role: 'coder' }, delay_s: 9, cost_usd: 0.64, text: 'Built the Sales report.', edits: [
        { path: 'src/reports/sales/index.html', content: read('index.html') }, { path: 'src/reports/sales/report.css', content: read('report.css') },
        { path: 'src/reports/sales/report.js', content: read('report.js') }, { path: 'src/reports/sales/data.js', content: read('data.js') },
      ] },
      { match: { role: 'reviewer' }, delay_s: 1.6, cost_usd: 0.12 },
    ],
  }
}

/** The issues that keep the board busy while the build tickets run, and how long their agents take. */
const PLAN = `## Goal

Build this ticket's part of the Sales report in \`src/reports/sales/\`, as the approved design shows it.

## Approach

Plain HTML, CSS and SVG, no chart library. Follow the brain's notes: numbers use tabular figures, the region filter
drives every number, and sales months are counted in UTC.

## Layout

- Desktop: the header (brand, period, region switch, Export CSV), the headline revenue, four KPIs in a row, the
  monthly chart, then the regions beside the top products.
- Phone (360 px): the header stacks, the KPIs go 2 by 2, the regions and the table stack, and the table drops Units.

## Steps

1. Read the totals from the orders API, grouped by month (UTC), region and product.
2. Build the panels and wire the region filter to every number.
3. Add the CSV export and the loading and empty states.

## Tests

- Unit tests for the monthly, regional and product totals, including an order at midnight UTC.
- Stub: R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12 (the screenshot specs come with the shop's Playwright setup)

## Open questions

None.
`

export const BUSY = [{ n: 4, role: 'coder' }, { n: 1, role: 'planner' }, { n: 7, role: 'coder' }]
export function busyRules() {
  return BUSY.map((b) => ({ match: { issue: b.n, role: b.role }, delay_s: 3600 }))
}
