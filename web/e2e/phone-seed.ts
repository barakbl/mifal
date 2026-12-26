// Seed data for the phone audit (docs/phone-audit.md): enough content that every page has something to lay out.
// Alpha issues 70-89 belong to the audit (see the ownership list in global-setup.ts). Every step is best effort and
// reports what it could not seed: a missing seed makes a page emptier, it does not fail the audit.
import { expect, type APIRequestContext, type Page } from '@playwright/test'
import { labAsk, labBefore, labBlocks, labDecided, labDetail, labEnded, labStopped, labTicketPlans, MANY } from '../src/features/lab/fixtures'
import { makeShortRunLanes } from '../src/features/dashboard/fixtures'
import { addFakeIssues, api, readFakeGithub, type NewFakeIssue } from './helpers'

export interface Seeded { dailyId: string | null; notes: string[] }

const LONG = 'A long line of text without any break opportunity at all, such as a path like web/src/features/board/components/BoardColumnHeaderWithAVeryLongName.tsx and a URL https://example.com/a/very/long/path/that/keeps/going/and/going'

async function waitFor<T>(fn: () => Promise<T | null | false | undefined>, ms = 45_000): Promise<T | null> {
  const end = Date.now() + ms
  for (;;) {
    const v = await fn().catch(() => null)
    if (v) return v
    if (Date.now() > end) return null
    await new Promise((r) => setTimeout(r, 500))
  }
}

export async function seed(request: APIRequestContext): Promise<Seeded> {
  const notes: string[] = []
  const have = new Set(readFakeGithub().issues.map((i) => i.number))
  // 70: finished by the fake agent (a run with every step kind of the default workflow); 71-73: more runs, so the
  // board has cards in several columns; 75: waits at a question with four answers (autonomy 2); 76-79: long titles and many labels; 80-89: plain backlog cards
  const titles: Record<number, string> = { 70: 'Phone audit: a run with every step kind', 71: 'Phone audit: second run', 72: 'Phone audit: third run', 73: LONG, 74: 'Phone audit: tip [fake:tip:opus:high]', 75: 'Phone audit: a question with four answers [fake:ask-four]' }
  const add: NewFakeIssue[] = []
  for (let n = 70; n <= 89; n++) {
    if (have.has(n)) continue
    add.push({ number: n, title: titles[n] ?? (n < 80 ? `Phone audit: ${LONG.slice(0, 60 + n)}` : `Phone audit backlog card ${n}`), labels: n % 2 ? ['bug', 'ui', 'help wanted', 'documentation'] : ['enhancement'] })
  }
  addFakeIssues(add)
  // the server picks the new issues up on its next sync
  const seen = await waitFor(async () => (await request.post(`${api()}/issues/70/move`, { data: { to: 'ready', workflow: 'default' } })).status() < 300)
  if (!seen) notes.push('issue 70 never reached the board: no run to look at')
  // 75 asks a question with four answers (#1474): the Planner asks it at autonomy 2, so the run waits there and /inbox shows it
  const level = await waitFor(async () => (await request.put(`${api()}/issues/75/autonomy`, { data: { level: 2 } })).status() === 200)
  if (!level) notes.push('could not set autonomy 2 on #75: its run does not wait at a question')
  for (const n of [71, 72, 74, 75]) await request.post(`${api()}/issues/${n}/move`, { data: { to: 'ready', workflow: 'default' } }).catch(() => null)
  // 80 and 81 sit on the board's Backlog (the other plain cards stay untriaged): the board's "Ticket sheet of a card without a run" opens one of them
  for (const n of [80, 81]) await request.post(`${api()}/issues/${n}/move`, { data: { to: 'backlog', workflow: 'default' } }).catch(() => null)
  const run = await waitFor(async () => {
    const res = await request.get(`${api()}/runs?ticket=70`)
    const list = (await res.json()) as { status?: string; state?: string; seq?: number }[]
    const r = list[0]
    return r && ['done', 'succeeded', 'failed', 'cancelled', 'waiting'].includes(String(r.status ?? r.state)) ? r : null
  }, 120_000)
  if (!run) notes.push('run 70/1 did not finish in time: the run page shows a run that is still going')
  // 71, 72 and 74 (the one with a Planner tip: the dashboard's Model tips section needs a finished run with a tip) must be finished too: pages that list runs (triage, the dashboard) must not depend on how far they got
  for (const n of [71, 72, 74, 75]) {
    const done = await waitFor(async () => {
      const list = (await (await request.get(`${api()}/runs?ticket=${n}`)).json()) as { status?: string; state?: string }[]
      return list[0] && ['done', 'succeeded', 'failed', 'cancelled', 'waiting'].includes(String(list[0].status ?? list[0].state)) ? list[0] : null
    }, 120_000)
    if (!done) notes.push(`run ${n}/1 did not finish in time: pages that list runs may differ between audits`)
  }

  // a long Daily transcript
  let dailyId: string | null = null
  const started = await request.post(`${api()}/dailies`, { data: { user_id: 'phone-audit', name: 'Phone Audit' } })
  if (started.ok()) {
    const view = (await started.json()) as { id?: string; daily?: { id: string } }
    dailyId = String(view.id ?? view.daily?.id ?? '') || null
    if (dailyId) {
      for (let i = 0; i < 24; i++) {
        await request.post(`${api()}/dailies/${dailyId}/messages`, { data: { user_id: 'phone-audit', name: 'Phone Audit', text: i % 3 === 0 ? LONG : `Message ${i}: finished the thing, working on the next thing, blocked on nothing.` } }).catch(() => null)
      }
      await request.post(`${api()}/dailies/${dailyId}/end`, { data: { user_id: 'phone-audit', name: 'Phone Audit' } }).catch(() => null)
    }
  } else notes.push(`could not start a daily: ${started.status()}`)
  if (!dailyId) notes.push('no daily: /dailies/{id} and /daily/{id} show their not-found state')
  // the merge manager is on, so the board shows its "Merge manager" button (and its dialog is audited); last, so the runs above finish as before
  try {
    const settings = await (await request.get('/api/settings')).json()
    const put = await request.put('/api/settings', { data: { ...settings, merge_manager: true } })
    if (!put.ok()) notes.push(`could not turn the merge manager on: ${put.status()}: the board has no Merge button`)
  } catch (e) { notes.push(`could not turn the merge manager on: ${String(e)}`) }
  return { dailyId, notes }
}

/**
 * The "Deploy all merged" block (GET /deploy/merged): the fake server has no merged commit to ship, so the page's
 * answer is filled in with long titles, three tickets and a long subject. `?merged=` on the page's URL picks the state:
 * waiting (the default), unknown (the typed yes with what would be lost), running, or failed (the decision buttons).
 */
export function mergedView(kind: string): Record<string, unknown> {
  const sha = (c: string) => c.repeat(40)
  const tickets = [14, 15, 18].map((number, i) => ({ number, title: i % 2 ? LONG.slice(0, 80) : `Phone audit: merged ticket ${number}`, seq: 1, workflow: 'default', sha: sha(String(i + 1)), risk: i === 2 ? 'high' : 'low', wait_for: 'approval' }))
  const base = {
    state: 'waiting', configured: true, paused: false, expect: 'phoneaudit01', base: 'main',
    live: { known: true, sha: sha('a'), release: 'r20261220', at: '2026-12-20T10:00:00Z', reason: '' },
    target: { sha: sha('3'), subject: LONG.slice(0, 90), at: '2026-12-25T09:00:00Z', is_revert: false },
    relation: 'newer', needs_yes: false, risk: 'high', tickets, other_commits: 2, lost: [], blocked: null, running: null, next: [], failed: null,
  }
  if (kind === 'unknown') {
    return { ...base, live: { known: false, sha: null, release: '', at: '', reason: 'nothing was deployed through mifal yet' }, relation: 'unknown', needs_yes: true }
  }
  if (kind === 'diverged') {
    return { ...base, relation: 'diverged', needs_yes: true, lost: [{ sha: sha('9'), subject: LONG.slice(0, 70) }, { sha: sha('8'), subject: 'A hotfix that is live' }] }
  }
  if (kind === 'running') {
    return { ...base, state: 'running', running: { id: '18-1-20261225T100000Z', source: 'button', sha: sha('3'), tickets: [14, 15, 18], step: 'smoke', started_at: '2026-12-25T10:00:00Z', link: '/r/alpha/runs/18/1' }, next: [19], blocked: { reason: 'busy', text: 'Another deploy or smoke test is running' } }
  }
  if (kind === 'failed') {
    return {
      ...base, state: 'failed', tickets: [],
      failed: { id: '18-1-20261225T100000Z', sha: sha('3'), release: 'r20261225', tickets: [14, 15, 18], error: `The smoke tests failed: ${LONG.slice(0, 120)}`, link: '/r/alpha/runs/18/1', rollback_to: 'r20261220', toggle: 'mifal-70-phone-audit', suggested_fix: 18, rolled_back: false, fix_ticket: null },
    }
  }
  return base
}

/**
 * Brings a board column into view, so the shot and the checks show it: the chip of the column on a phone (below 768 px the
 * board shows one column at a time), else the board's own scroll moves the column to the middle. Then `expect` is scrolled into view and must be in view.
 */
export async function showColumn(page: Page, column: string, expectSelector?: string): Promise<void> {
  const chip = page.getByTestId(`chip-${column}`)
  if (await chip.isVisible().catch(() => false)) await chip.click()
  else await page.getByTestId(`column-${column}`).evaluate((el) => el.scrollIntoView({ inline: 'center', block: 'nearest' }))
  if (expectSelector) {
    // the block can lie below the first screen (a phone's header, banner and chips come first): scroll it up, then it must be in view
    const block = page.locator(expectSelector).first()
    await block.scrollIntoViewIfNeeded({ timeout: 10_000 })
    await expect(block, `the ${column} column shows ${expectSelector}`).toBeInViewport({ timeout: 10_000 })
  } else await expect(page.getByTestId(`column-${column}`)).toBeInViewport({ timeout: 10_000 })
}

const LONG_WORD = 'web/src/features/knowledge/components/ExtremelyLongUnbrokenIdentifierWithoutAnyBreakOpportunity_and_more_text.tsx'

/**
 * Pages whose content the fake server cannot produce (brain notes waiting for approval, pending follow-ups) get their
 * API answer filled in from the page (`page.route`), so the layout of those pages is audited with content: long
 * unbroken titles, paths and diffs, the data that broke them on a phone (the Knowledge page at 600 px, the Follow-ups
 * list with its Ask button). Only the GET of the list is replaced; every other call goes to the server.
 */
export async function mockContent(page: Page, pattern: string): Promise<void> {
  if (pattern === '/r/:repo/knowledge') {
    await page.route((u) => u.pathname === '/api/repos/alpha/brain', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const real = (await (await route.fetch()).json()) as { pending?: Record<string, unknown> }
      const note = (i: number) => ({
        id: `phone-${i}`, path: `repos/alpha/gotchas/${LONG_WORD}-${i}.md`, change: 'added', title: LONG.slice(0, 90 + i), type: 'gotcha', kind: 'gotcha', team: i % 2 === 0,
        diff: `+# ${LONG}\n+\n+${LONG_WORD}${LONG_WORD}\n`, body_md: `# ${LONG}\n\n${LONG_WORD}${LONG_WORD}\n`, why: LONG, solves: LONG, trigger: 'failure', evidence: [LONG_WORD, LONG_WORD], runs: 2,
      })
      await route.fulfill({ json: { ...real, pending: { branch: 'brain/pending', base: 'main', created_at: '2026-12-01T10:00:00Z', updating: false, error: null, ...(real.pending ?? {}), notes: [note(1), note(2), note(3)] } } })
    })
  }
  if (pattern === '/r/:repo/lab/:id?') {
    // the Lab is off in the fake server: switch its toggle on in the answer of /api/features and show the many-items list
    await page.route((u) => u.pathname === '/api/features', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const real = (await (await route.fetch()).json()) as { toggles: { name: string; state: string }[] }
      await route.fulfill({ json: { ...real, toggles: real.toggles.map((t) => (t.name === 'mifal-1384-lab' ? { ...t, state: 'on' } : t)) } })
    })
    await page.route((u) => u.pathname === '/api/repos/alpha/lab/blocks', (route) => route.fulfill({ json: labBlocks() })) // the wizard's choices (#1460)
    await page.route((u) => u.pathname === '/api/repos/alpha/lab/experiments', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      await route.fulfill({ json: MANY })
    })
    // #1422: the ended experiments of the list, read in full (65 waits for a decision, 64 is decided, 63 was stopped); the others stay as they were
    const row = (id: number) => MANY.items.find((e) => e.id === id)!
    await page.route((u) => /^\/api\/repos\/alpha\/lab\/experiments\/(63|64|65)$/.test(u.pathname), async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const id = Number(new URL(route.request().url()).pathname.split('/').pop())
      const base = { id, question: row(id).question, updated: row(id).updated }
      await route.fulfill({ json: id === 63 ? labStopped(base) : id === 64 ? labDecided('leaning', 'new_experiment', 'Promising, but not enough. Try it on tickets we have not used yet.', base) : labEnded('clear', { ...base, state: 'counted' }) })
    })
    // #1462: a draft with the facts before approval, and the questions of the "ask in plain words" panel in each of its states
    await page.route((u) => u.pathname === '/api/repos/alpha/lab/experiments/68', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      await route.fulfill({ json: labDetail({ id: 68, state: 'draft', replicates: null, question: row(68).question, updated: row(68).updated, budget_usd: 20, before: labBefore() }) })
    })
    const asks = { run1: labAsk('running', { id: 'run1' }), miss1: labAsk('missing', { id: 'miss1' }), cant1: labAsk('cannot', { id: 'cant1' }), fail1: labAsk('failed', { id: 'fail1' }), plan1: labAsk('unholdable', { id: 'plan1' }) }
    await page.route((u) => /^\/api\/repos\/alpha\/lab\/ask\/\w+$/.test(u.pathname), async (route) => {
      const found = asks[new URL(route.request().url()).pathname.split('/').pop() as keyof typeof asks]
      await route.fulfill(found ? { json: found } : { status: 404, json: { detail: 'error: no question. next: ask it again' } })
    })
    await page.route((u) => /^\/api\/repos\/alpha\/lab\/experiments\/\d+\/tickets\/\d+$/.test(u.pathname), async (route) => {
      await route.fulfill({ json: labTicketPlans(Number(new URL(route.request().url()).pathname.split('/').pop())) })
    })
  }
  if (pattern === '/dashboard') {
    // #1502: two lanes with a run shorter than 44 px and a merge right after it, so the audit finds a merge bar on a run bar every time (real runs and merges depend on timing)
    await page.route((u) => u.pathname === '/api/dashboard', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const real = (await (await route.fetch()).json()) as { lanes: unknown[]; total_lanes: number }
      const extra = makeShortRunLanes(Date.now())
      await route.fulfill({ json: { ...real, lanes: [...extra, ...real.lanes], total_lanes: real.total_lanes + extra.length } })
    })
    // #1473: the two question blocks with numbers and lists (the fake seed has no answered question round, so the real answer is the "too early" one)
    const row = (n: number) => ({ repo: 'alpha', ticket: String(70 + n), seq: 1, question_id: 'q1', question: `Phone audit question ${n}: ${LONG.slice(0, 70)}`, answers: ['Count it as a result', 'Try once more, then count it', LONG.slice(0, 60)], reason: n % 2 ? 'unclear' : null, first: 'Count it as a result', final: 'Try once more, then count it' })
    const some = (n: number) => ({ count: n, items: Array.from({ length: Math.min(n, 2) }, (_, i) => row(i + 1)) })
    await page.route((u) => u.pathname === '/api/dashboard/questions', (route) => route.fulfill({
      json: {
        recommendations: {
          too_early: false, measured: 25, same_as_mifal: some(20), random_share: 0.333, before: { count: 41, total: 46, marked: "answered with mifal's pick shown first" },
          mifal_changed_mind: some(2), assistant_changed_mind: some(1), kept_different: some(3),
          who_differed: { only_owner: some(2), only_mifal: some(1), only_assistant: some(1), all: some(1) }, not_counted: some(1),
        },
        clarity: {
          too_early: false, asked: 25, sentence: 'Most often it was hard because the question was not clear: the questions need clearer words.',
          not_sure: { ...some(5), share: 0.2, per_week: [{ week: '2026-W51', ...some(2) }, { week: '2026-W52', ...some(3) }] },
          reasons: { unclear: some(3), cant_choose: some(1), dont_care: some(0), not_given: some(1) }, own_words: some(2), not_counted: some(1),
          by_shape: { old: { questions: some(4), not_sure: some(1), own_words: some(0) }, new: { questions: some(21), not_sure: some(4), own_words: some(2) } },
        },
      },
    }))
  }
  if (pattern === '/r/:repo/runs/:ticket/:seq') {
    // #1473: the waiting question has an answer round (the fake repo has the setting off): the options in a stored order, no pick
    await page.route((u) => /\/api\/repos\/alpha\/runs\/\d+\/1\/steps\/[^/]+$/.test(u.pathname), async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const res = await route.fetch()
      const body = (await res.json()) as { review?: { kind: string; answered_at: string | null; question_items?: { id: string; recommended: string | null; recommended_why: string; options: { id: string }[] }[]; picks?: unknown } }
      if (body.review?.kind === 'questions' && !body.review.answered_at && body.review.question_items?.length) {
        const items = body.review.question_items
        for (const q of items) { q.recommended = null; q.recommended_why = ''; q.options.reverse() }
        body.review.picks = { round: 1, state: 'first', assistant_state: 'open', measured: true, questions: items.map((q) => ({ id: q.id, order: q.options.map((o) => o.id), not_sure: false, reason: null, first: null })) }
      }
      await route.fulfill({ response: res, json: body })
    })
  }
  if (pattern === '/r/:repo/daily') {
    // "Since last daily: 4 merged · 1 failed · …": the recap line with its "·" separators (the #729 wrap case)
    await page.route((u) => u.pathname === '/api/repos/alpha/dailies/preview', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const real = (await (await route.fetch()).json()) as Record<string, unknown>
      const t = (n: number) => ({ number: n, title: LONG.slice(0, 60), url: null, detail: 'merged', origin: null, at: '2026-12-10T10:00:00Z', run_seq: 1 })
      const recap = {
        since: '2026-12-01T09:12:00Z', until: '2026-12-11T09:00:00Z', capped: true,
        merged: [{ ...t(21), pr: 1021, total_ms: 5_400_000, cost_usd: 1.5, longest_phase: 'Coding', longest_phase_ms: 3_000_000 }],
        failed: [{ ticket: 22, title: LONG.slice(0, 60), url: null, run_seq: 1, status: 'failed', step: '04-coder', reason: 'step_failed: tests', at: '2026-12-10T11:00:00Z' }],
        closed: [t(23)], new: [t(24)],
        items: [{ id: 'i1', title: 'Retry login', status: 'proposed', ticket: null, ticket_state: null, url: null }],
        counts: { merged: 1, failed: 1, closed: 1, new: 1, open_items: 1 },
      }
      await route.fulfill({ json: { ...real, recap } })
    })
  }
  if (pattern === '/r/:repo/w/:workflow') {
    // the seed's workflow has no Prod verify node, so the board has no Deploying column: add it, so the "Deploy all merged" block is laid out
    await page.route((u) => u.pathname === '/api/repos/alpha/workflows/default/board', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const real = (await (await route.fetch()).json()) as { columns: { id: string; kind: string }[] }
      if (real.columns.some((c) => c.kind === 'deploying')) return route.fulfill({ json: real })
      const at = real.columns.findIndex((c) => c.kind === 'failed')
      const column = { id: 'deploying', kind: 'deploying', title: 'Deploying', node_ids: [], node_type: null, count: 0 }
      await route.fulfill({ json: { ...real, columns: at < 0 ? [...real.columns, column] : [...real.columns.slice(0, at), column, ...real.columns.slice(at)] } })
    })
  }
  if (pattern === '/r/:repo/deploy' || pattern === '/r/:repo/w/:workflow') {
    await page.route((u) => u.pathname === '/api/repos/alpha/deploy/merged', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      // the page that asked (its Referer), not page.url(): while the page loads, page.url() can still be the previous address
      const asking = route.request().headers()['referer'] ?? route.request().frame().url() ?? page.url()
      await route.fulfill({ json: mergedView(new URL(asking).searchParams.get('merged') ?? 'waiting') })
    })
  }
  if (pattern === '/r/:repo/deploy/:sha') {
    // `abc1234` is not a pending commit of the fake repo, so the server answers 422 and the page shows its error state with a console
    // error. A release with long content is what the page is for: the commits, tickets and warnings it lays out.
    await page.route((u) => u.pathname === '/api/repos/alpha/deploy/release/abc1234', async (route) => {
      if (route.request().method() !== 'GET') return route.fallback()
      const commit = (n: number) => ({ sha: `abc123${n}`, subject: n % 2 ? LONG : `Fix the badge that wraps at 360 px (#${70 + n})`, at: '2026-12-01T10:00:00Z', ticket: 70 + n, pr: 100 + n, in_prod: false, verified: n % 2 === 0 })
      await route.fulfill({
        json: {
          commit: commit(1), commits: [commit(1), commit(2), commit(3)],
          tickets: [70, 71, 72].map((number, i) => ({ number, title: i % 2 ? LONG.slice(0, 80) : `Phone audit: ticket ${number}`, sha: `abc123${i + 1}`, umbrella: false, parent: null, toggle_names: i === 0 ? ['mifal-70-phone-audit'] : [] })),
          toggles: [{ name: 'mifal-70-phone-audit', state: 'off', ticket: 70, in_release: true }], toggles_available: true,
          warnings: [{ kind: 'unverified', text: `Commit abc1231 was not verified in a sandbox. ${LONG.slice(0, 90)}` }],
          verified: false, last_deployed: { sha: 'def5678', subject: 'The last release', at: '2026-11-30T10:00:00Z', source: 'deploy', release: 'r1', job: 'j1', commits: 3 },
          summary: { features: ['Phone audit: a feature with a long description that wraps on a narrow screen'], fixes: [LONG.slice(0, 70)] },
          risks: [{ sha: 'abc1231', why: LONG.slice(0, 100), mitigation: 'Turn the toggle off first', level: 'medium', source: 'rule' }], overall_risk: 'medium',
          live_check: { relation: 'diverged', live_sha: 'def5678', live_release: 'r1', reason: '', lost: [{ sha: 'def5679', subject: LONG.slice(0, 80) }, { sha: 'def567a', subject: 'A hotfix that is live' }] },
        },
      })
    })
  }
  if (pattern === '/r/:repo/follow-ups') {
    // the page also renders its "Ask" button (the floating chat button, WithFollowUpsChat) next to these items
    await page.route((u) => u.pathname === '/api/repos/alpha/follow-ups', async (route) => {
      if (route.request().method() !== 'GET' || new URL(route.request().url()).searchParams.has('status')) return route.fallback()
      const item = (id: number) => ({
        id, summary: id % 2 ? LONG : `Follow-up ${id}: the badge wraps at 360 px`, detail: LONG, reviewer: 'UX review', run_ticket: '70', run_seq: 1, step_id: 'ux-review',
        status: 'pending', ticket_number: null, ticket_url: null, created_at: '2026-12-01T10:00:00Z', impact: id % 3 ? 'high' : 'low', effort: 'S', category: 'ui',
        file: LONG_WORD, line: 12, pr_number: null, workflow_id: 'default', ranked_by: 'reviewer', group_ticket: null, ticket_title: LONG.slice(0, 80), seen: 1,
      })
      await route.fulfill({ json: [1, 2, 3, 4, 5, 6].map(item) })
    })
  }
}
