// The homepage's third set of screenshots (docs/site.md): an autonomous umbrella on its owner's turn, the Challenger's board and a
// Lab experiment with its verdict. All three are behind a toggle and need weeks of real runs to have something to show, so their
// APIs are answered from the page. Everything is invented (acme/orbit): no number here is a result about a real model.
import type { Page, Route } from '@playwright/test'
import { CHANCE_63, COUNT_63, labEnded, labItem } from '../src/features/lab/fixtures.ts'
import type { Demo, Save, Settle } from './site-extras.ts'
import { UMBRELLA_ISSUE, umbrellaLog, umbrellaResult } from './site-proof-umbrella.ts'

const DAY = 24 * 3600 * 1000
const ago = (days: number) => new Date(Date.now() - days * DAY).toISOString()
const json = (route: Route, body: unknown) => route.fulfill({ json: body })

/** One toggle on; the others as the server has them. */
async function toggleOn(page: Page, name: string) {
  await page.route('**/api/features', async (route) => {
    try {
      const res = await route.fetch()
      const view = (await res.json()) as { toggles: { name: string; state: string }[] }
      view.toggles = view.toggles.map((t) => (t.name === name ? { ...t, state: 'on' } : t))
      await route.fulfill({ response: res, json: view })
    } catch {
      /* the page closed while the request was in flight */
    }
  })
}

// ---- the autonomous umbrella ------------------------------------------------------------------------------------------

/** The page of a finished autonomous umbrella. `base` is a run of the demo that ended: its record, as the umbrella's own run. */
async function mockUmbrella(page: Page, api: string, repo: string, base: number) {
  await toggleOn(page, 'mifal-1522-autonomous-umbrella')
  const detail = (await (await fetch(`${api}/runs/${base}/1`)).json()) as { record: Record<string, unknown> }
  const record = {
    ...detail.record, ticket: String(UMBRELLA_ISSUE), seq: 1, kind: 'umbrella', status: 'running', steps: [], active: [], pr: null, finished_at: null, cost_usd: 0,
    issue: { number: UMBRELLA_ISSUE, title: 'Orbits can be sorted into folders', url: `https://github.com/acme/orbit/issues/${UMBRELLA_ISSUE}` },
    branch: `mifal/umbrella-${UMBRELLA_ISSUE}`, created_at: ago(0.34), started_at: ago(0.34),
  }
  const own = { ...detail, record, autonomous_seq: 1 }
  const root = `**/api/repos/${repo}`
  await page.route(`${root}/runs/${UMBRELLA_ISSUE}/1`, (r) => json(r, own))
  await page.route(`${root}/runs?ticket=${UMBRELLA_ISSUE}**`, (r) => json(r, []))
  await page.route(`${root}/runs/${UMBRELLA_ISSUE}/1/events`, (r) => json(r, []))
  await page.route(`${root}/umbrella/${UMBRELLA_ISSUE}/result`, (r) => json(r, umbrellaResult()))
  await page.route(`${root}/umbrella/${UMBRELLA_ISSUE}/log`, (r) => json(r, umbrellaLog()))
}

// ---- the Challenger ---------------------------------------------------------------------------------------------------

type Card = Record<string, unknown> & { id: number }
const ev = (type: string, ref: string, fact: string) => ({ type, ref, fact })

function card(id: number, target: string, state: string, title: string, days: number, over: Record<string, unknown> = {}): Card {
  return {
    id, target, state, title, kind: 'R1', subject: '', pattern_key: `p-${id}`, claim: '', evidence: [], evidence_level: 1, proposal_kind: 'none', proposal_text: '',
    trade: '', ugly: '', cost_amount: null, cost_unit: '$ a week', outcome: null, linked_ticket: null, linked_fact_checks: [], created_at: ago(days + 2), updated_at: ago(days),
    plain: { summary: '', gain: '', risk: '' }, ...over,
  }
}

const CARDS: Card[] = [
  card(31, 'brain', 'new', 'Does the note "poll with a deadline, never sleep" change what agents write?', 1, {
    evidence: [ev('note', 'tests/poll-with-deadline.md', 'Read by 64 runs.')], cost_amount: 1.4,
  }),
  card(32, 'setup', 'new', 'Does the research step earn its cost on one-file tickets?', 2, { evidence: [ev('run', '41/1', '11 one-file tickets in 30 days.')], cost_amount: 4.2 }),
  card(29, 'brain', 'testing', 'Is the note "exports need the old date format" still true?', 1, {
    evidence: [ev('note', 'exports/date-format.md', 'The code it cites changed last week.')], evidence_level: 2, cost_amount: 0.9,
    linked_fact_checks: ['grep -n "DATE_FORMAT" app/exports.py  (expects %d/%m/%Y)'], fact_check: { id: 7, result: 'running', at: ago(0.1) },
  }),
  card(27, 'run', 'your_call', 'Do web tickets need a second code round because the plan skips the type file?', 2, {
    evidence: [ev('run', '44/1', '12 of 29 web runs had rework.'), ev('run', '52/1', 'In 9 of the 12 the first failed check was the type check.'), ev('run', '57/1', 'None of the 9 plans named the type file.')],
    proposal_kind: 'ticket_draft', proposal_text: 'The Planner names the matching type file in every web plan.', cost_amount: 18.4, waiting_since: ago(2),
  }),
  card(26, 'owner', 'your_call', 'Do you send plans back for their wording more than for what they do?', 3, {
    evidence: [ev('run', '39/1', '4 of your 11 send-backs asked only for wording.'), ev('run', '47/1', 'None of the 4 plans changed a step.')], cost_amount: 3.1, waiting_since: ago(3),
  }),
  card(23, 'run', 'applied', 'Does the flaky-test hunt rerun tests that are already fixed?', 5, {
    evidence: [ev('run', '35/1', '6 of 14 hunted tests had a fix merged after the failure.')], proposal_kind: 'ticket_draft', linked_ticket: 61, cost_amount: 7.8,
    proposal_text: 'Skip a flaky test whose fix merged after the failure.',
    effect: { text: 'the cost per merged ticket down 10% within 14 days', metric: 'S1', direction: 'down', size: 0.1, window_days: 14, applied_at: ago(5), due_at: ago(-9), status: 'pending' },
  }),
  card(21, 'brain', 'applied', 'Is "a deploy needs the worker restarted" still true?', 6, {
    evidence: [ev('note', 'deploy/restart-worker.md', 'The deploy script has had no restart step for a month.')], evidence_level: 2, cost_amount: 0.8,
    proposal_kind: 'own_action', proposal_text: 'Retired the note. Undo brings it back.', fact_check: { id: 5, result: 'flipped', at: ago(6) },
  }),
  card(18, 'run', 'closed', 'Do conflict runs start before main settles?', 9, { outcome: 'worked', cost_amount: 6.2 }),
  card(15, 'setup', 'closed', 'Would a smaller model do the plan check as well?', 12, { outcome: 'did_not_work', cost_amount: 5 }),
  card(12, 'run', 'closed', 'Do Friday runs fail more often than the rest of the week?', 15, { outcome: 'not_proven', cost_amount: 0.5 }),
]

async function mockChallenger(page: Page, repo: string) {
  await toggleOn(page, 'mifal-1204-challenger')
  const spent = 9.4
  const week = (n: number, usd: number) => ({ week: `W${n}`, starts_at: ago(7 * n), spent_usd: usd })
  const budget = {
    week: 'W0', week_starts_at: ago(3), resets_at: ago(-4), cap_usd: 25, spent_usd: spent, reserved_usd: 0, remaining_usd: 25 - spent,
    by_kind: { look: 6.1, fact_check: 3.3 }, by_challenge: [], by_billing: { api: spent }, kinds: [], blocked: null, weeks: [week(3, 14.2), week(2, 11.8), week(1, 17.5), week(0, spent)], ledger: [],
  }
  await page.route(`**/api/repos/${repo}/challenges**`, (route) => {
    const p = new URL(route.request().url()).pathname.replace(`/api/repos/${repo}/challenges`, '')
    if (p === '/budget') return json(route, budget)
    if (p === '/last-look') return json(route, null)
    if (p === '/dropped') return json(route, { dropped: 0 })
    if (p === '/rulings') return json(route, [])
    if (p === '/actions') return json(route, { actions: [], used: 1, limit: 5 })
    return json(route, CARDS)
  })
  await page.route(`**/api/repos/${repo}/fact-checks**`, (route) => json(route, []))
}

// ---- the Lab ----------------------------------------------------------------------------------------------------------

const EXPERIMENT = 12
const OLD_TICKETS = [
  'Show the launch date in the orbit list', 'Undo a deleted orbit within an hour', 'The search forgets its filters after going back', 'Export the monthly report as a PDF',
  'Warn when two orbits share a name', 'Two people edit one orbit and the last one wins', 'Add a dark theme to the detail page', 'Upload of a large file times out',
  'Round distances the same way everywhere', 'Remind an owner of an orbit without a review', 'The list shows a removed orbit after a reload', 'Give each team its own regions',
]

async function mockLab(page: Page, repo: string) {
  await toggleOn(page, 'mifal-1384-lab')
  const question = 'Does high effort help the Planner name the right files?'
  const full = labEnded('clear', {
    id: EXPERIMENT, repo, question, created: ago(3), updated: ago(0.2), locked_at: ago(2),
    events: [{ at: ago(0.2), kind: 'state', from_state: 'running', to_state: 'counted', who: 'lab', note: '' }],
  })
  const detail = { ...full, ticket_rows: (full.ticket_rows ?? []).map((r, i) => ({ ...r, ticket: 20 + i, title: OLD_TICKETS[i % OLD_TICKETS.length] })) }
  detail.result = { ...detail.result!, left_out: detail.ticket_rows.filter((r) => r.left_out).map((r) => ({ ticket: r.ticket, reason: r.left_out! })) }
  const row = (id: number, over: Parameters<typeof labItem>[0] extends infer P ? Omit<P, 'id'> : never) => labItem({ id, repo, ...over })
  const list = {
    count: { ...COUNT_63, counted: 9, with_difference: 3, expected_false: 0.5, chance_text: CHANCE_63.replace('63 Trials', '9 Trials').replace('about 3 of them', 'less than 1 of them') },
    items: [
      row(14, { state: 'waiting', question: 'Do brain notes help the Planner name the right files?', budget_usd: 26, updated: ago(0.1) }),
      row(13, { state: 'running', question: 'Is low effort enough for the Planner on small tickets?', budget_usd: 20, spent_usd: 6.2, updated: ago(0.05), progress: { tickets: 20, counted: 7, left_out: 0, to_come: 13 } }),
      row(EXPERIMENT, { state: 'counted', question, verdict: 'clear', result: { mean_difference: 0.095 }, budget_usd: 14, spent_usd: 9.84, updated: ago(0.2) }),
      row(11, { question: 'Is max effort worth its price for the Planner?', verdict: 'no_difference_seen', result: { mean_difference: 0.01 }, budget_usd: 32, spent_usd: 21.4, updated: ago(4) }),
      row(10, { state: 'counted', self_check: 'same_against_same', question: 'Does the Lab find no difference when both sides are the same?', verdict: 'no_difference_seen', result: { mean_difference: 0.001 }, budget_usd: 60, spent_usd: 7.7, updated: ago(6) }),
      row(9, { question: 'Do shorter instructions change which files the Planner names?', verdict: 'worse', result: { mean_difference: -0.09 }, budget_usd: 20, spent_usd: 10.1, updated: ago(8) }),
      row(8, { question: 'Does a longer turn limit help the Planner on large tickets?', verdict: 'not_proven', result: { mean_difference: 0.016 }, budget_usd: 20, spent_usd: 8.7, updated: ago(11) }),
    ],
  }
  await page.route(`**/api/repos/${repo}/lab/experiments`, (route) => json(route, list))
  await page.route(`**/api/repos/${repo}/lab/experiments/${EXPERIMENT}`, (route) => json(route, detail))
}

// ---- the shots --------------------------------------------------------------------------------------------------------

/** A run of the demo that has ended (site-shots.ts runs #4 to the end first). */
const ENDED_RUN = 4

export async function shootProof(page: Page, d: Demo, scheme: string, save: Save, settle: Settle) {
  const open = async (path: string, testId: string, height: number) => {
    await page.setViewportSize({ width: 1440, height })
    await page.goto(`${d.base}/r/${d.repo}${path}`)
    await page.getByTestId(testId).waitFor({ state: 'visible', timeout: 30_000 })
    await settle(page)
  }
  const done = () => page.unrouteAll({ behavior: 'ignoreErrors' })

  // the owner's turn: the result, the promises, the money and the tickets, with the decision bar under them
  await mockUmbrella(page, d.api, d.repo, ENDED_RUN)
  await open(`/runs/${UMBRELLA_ISSUE}/1`, 'result-summary', 1214)
  await save(page, 'autonomous', scheme)
  await done()

  await mockChallenger(page, d.repo)
  await open('/challenger', 'challenge-27', 1000)
  await save(page, 'challenger', scheme)
  await done()

  // the verdict, up to the owner's decision
  await mockLab(page, d.repo)
  await open(`/lab/${EXPERIMENT}`, 'verdict-result', 1400)
  const decision = await page.getByText('Your decision', { exact: true }).boundingBox()
  await save(page, 'lab', scheme, { x: 0, y: 0, width: 1440, height: Math.floor((decision?.y ?? 1230) - 24) })
  await done()
  await page.setViewportSize({ width: 1440, height: 900 })
}
