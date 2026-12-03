// Realistic Board fixtures for unit tests and visual checks.
import type { Board, BoardCard, BoardColumn, CardRun, RuntimeStatus, StackState, SubTicket } from '@/lib/api/types'

export const NOW = Date.parse('2026-11-18T12:00:00Z')
const ago = (min: number) => new Date(NOW - min * 60_000).toISOString()

export function column(id: string, title: string, kind: BoardColumn['kind'], node_type: BoardColumn['node_type'] = null, count = 0): BoardColumn {
  return { id, kind, title, node_ids: [], node_type, count }
}

export const COLUMNS: BoardColumn[] = [
  column('backlog', 'Backlog', 'backlog'),
  column('ready', 'Ready', 'ready'),
  column('node:planner', 'Planner', 'node', 'agent'),
  column('node:coder', 'Coder', 'node', 'agent'),
  column('node:tests', 'Run tests', 'node', 'check'),
  column('group:reviews', 'All reviews · 4', 'group', 'join'),
  column('done', 'Done', 'done'),
  column('failed', 'Failed', 'failed'),
]

export function card(number: number, column: string, extra: Partial<BoardCard> = {}): BoardCard {
  return {
    number,
    title: `Issue number ${number}`,
    url: `https://github.com/acme/widgets/issues/${number}`,
    state: 'open',
    labels: [],
    author: 'octocat',
    assignees: [],
    created_at: ago(600 - number),
    updated_at: ago(300 - number),
    column,
    queue_pos: null,
    run: null,
    feedback_pending: false,
    workflow_id: null,
    needs_workflow: false,
    blocked_by: [],
    blocked_waiting: false,
    dependency_loop: false,
    overlaps: [],
    ...extra,
  }
}

export function run(extra: Partial<CardRun> = {}): CardRun {
  return {
    ticket: '1', seq: 1, kind: 'issue', status: 'running', current: ['Coder'], started_at: ago(3), duration_ms: null,
    cost_usd: 0.42, attempt_label: null, branches: [], error: null, pr: null, ...extra,
  }
}

export const RUNTIME: RuntimeStatus = {
  state: 'running', external_owner: null, active_workflows: ['default'], repo: 'acme/widgets', running: 1, queued: 1,
  max_concurrent: 3, last_sync_at: ago(1), sync_error: null, poll_interval_override_s: null, idle: false, poll_every_s: 30, needs_setup: [],
}

export function makeBoard(over: Partial<Board> = {}): Board {
  const cards: BoardCard[] = [
    card(1, 'backlog', { title: 'Add dark mode toggle to the settings page', labels: ['enhancement', 'ui'], assignees: ['dana'] }),
    card(2, 'backlog', { title: 'Crash when the config file is empty', labels: ['bug', 'mifal:failed'] }),
    card(3, 'ready', { title: 'Paginate the issues table', queue_pos: 0, run: run({ ticket: '3', status: 'queued', current: [], started_at: null }) }),
    card(4, 'ready', { title: 'Rename `foo` option to `bar` across the codebase and docs', queue_pos: 1 }),
    card(5, 'node:coder', { title: 'Retry failed webhook deliveries', run: run({ ticket: '5', attempt_label: 'try 2/3' }) }),
    card(6, 'group:reviews', {
      title: 'Support CSV export', run: run({
        ticket: '6', current: ['Security', 'UX'],
        branches: [
          { node_id: 'a', name: 'Code review', status: 'succeeded', verdict: 'approve' },
          { node_id: 'b', name: 'UI review', status: 'running', verdict: null },
          { node_id: 'c', name: 'UX review', status: 'succeeded', verdict: 'request_changes' },
          { node_id: 'd', name: 'Security review', status: 'pending', verdict: null },
        ],
      }),
    }),
    card(7, 'done', { title: 'Fix typo in README', state: 'closed', run: run({ ticket: '7', status: 'succeeded', current: [], duration_ms: 95_000, pr: { number: 31, url: 'https://github.com/acme/widgets/pull/31' } }) }),
    card(8, 'failed', {
      title: 'Migrate to the new logger', run: run({
        ticket: '8', status: 'failed', current: [], error: { reason: 'limit:run_cost', message: 'Run cost $5.02 exceeded the $5.00 limit', step: '04-coder' },
      }),
    }),
    card(9, 'failed', { title: 'Cancelled by someone', run: run({ ticket: '9', status: 'cancelled', current: [], error: { reason: 'cancelled', message: 'Cancelled', step: null } }) }),
  ]
  const columns = COLUMNS.map((c) => ({ ...c, count: cards.filter((x) => x.column === c.id).length }))
  return { repo: 'acme/widgets', workflow: 'default', workflow_version: 1, columns, cards, runtime: RUNTIME, synced_at: ago(1), ...over }
}

/** A big board for performance sanity checks. */
export function bigBoard(n = 200): Board {
  const b = makeBoard()
  const extra = Array.from({ length: n }, (_, i) => card(1000 + i, 'backlog', { title: `Backlog item ${i} with a reasonably long descriptive title`, labels: ['bug', 'ui', 'docs', 'help wanted'] }))
  const cards = [...b.cards, ...extra]
  return { ...b, cards, columns: b.columns.map((c) => ({ ...c, count: cards.filter((x) => x.column === c.id).length })) }
}

/** A board with a Review column: two waiting cards (questions, verify), one answered ("Resuming…"), risk + research on others. */
export function makeReviewBoard(): Board {
  const b = makeBoard()
  const reviewCol = column('review', 'Review', 'review', 'review')
  const cards: BoardCard[] = [
    ...b.cards,
    card(20, 'review', {
      title: 'Pick a date format for exports',
      run: run({
        ticket: '20', status: 'waiting', current: [], risk: { level: 'low', note: 'Pure formatting change' },
        review: { step_id: '04-planner-questions', node_name: 'Planner questions', kind: 'questions', since: ago(3 * 24 * 60), questions: 3, answered: false, comment_url: 'https://github.com/acme/widgets/issues/20#issuecomment-1' },
      }),
    }),
    card(21, 'review', {
      title: 'Bump the payments client',
      run: run({
        ticket: '21', status: 'waiting', current: [], risk: { level: 'high', note: 'Touches billing' },
        review: { step_id: '06-verify-task', node_name: 'Verify task', kind: 'verify', since: ago(30), questions: 0, answered: false, comment_url: null },
      }),
    }),
    card(22, 'review', {
      title: 'Answered and resuming',
      run: run({
        ticket: '22', status: 'queued', current: [],
        review: { step_id: '04-planner-questions', node_name: 'Planner questions', kind: 'questions', since: ago(90), questions: 2, answered: true, comment_url: null },
      }),
    }),
    card(23, 'node:planner', {
      title: 'Research the flaky provider',
      run: run({ ticket: '23', current: ['Research'], research: [4, 6], risk: { level: 'medium', note: 'Unknown API behaviour' } }),
    }),
  ]
  const columns = [...b.columns.slice(0, 5), reviewCol, ...b.columns.slice(5)].map((c) => ({ ...c, count: cards.filter((x) => x.column === c.id).length }))
  return { ...b, cards, columns }
}

/** a sub-ticket of an umbrella (stacked umbrellas UI) */
export function subTicket(number: number, stack_state: StackState, extra: Partial<SubTicket> = {}): SubTicket {
  return {
    number, title: `Part ${number}`, url: `https://github.com/acme/widgets/issues/${number}`,
    state: stack_state === 'merged' || stack_state === 'closed_not_planned' ? 'closed' : 'open',
    stack_state, blocked_by: [], stack_on: null, run_seq: null, pr: null, stack_hold: null, ...extra,
  }
}

/** an umbrella that tracks a chain of three sub-tickets: #11 merged, #12 stacked on it and in review, #13 waiting */
export function umbrellaCard(extra: Partial<BoardCard> = {}): BoardCard {
  return card(10, 'node:coder', {
    title: 'Umbrella: stacked work', umbrella: true, tracking: true, sub_done: 1, sub_total: 3, stack_enabled: true,
    sub_tickets: [
      subTicket(11, 'merged'),
      subTicket(12, 'in_review', { blocked_by: [11], stack_on: 11, run_seq: 1 }),
      subTicket(13, 'waiting_blocker', { blocked_by: [12] }),
    ],
    ...extra,
  })
}
