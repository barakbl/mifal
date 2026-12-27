// Pure board logic: grouping, filtering, drag rules, optimistic updates. No React.
import type { BlockerRef, Board, BoardCard, BoardColumn, CardRun } from '@/lib/api/types'

export const BACKLOG = 'backlog'
export const READY = 'ready'
export const DONE = 'done'
export const FAILED = 'failed'

/** True for columns that hold in-flow work (a node or a parallel group). */
export function isFlowColumn(col: Pick<BoardColumn, 'kind'> | undefined): boolean {
  return col?.kind === 'node' || col?.kind === 'group'
}

const REASONS: Record<string, string> = {
  retries_exhausted: 'Retries exhausted',
  step_error: 'A step failed',
  killed_outside: 'An agent was stopped from outside, twice',
  invalid_output: 'An agent returned no usable output',
  cancelled: 'Cancelled',
  set_aside: 'Set aside',
  no_changes: 'No changes to deliver',
  verify_failed: 'Prod verify failed',
  sandbox_failed: 'Sandbox check failed',
  git_error: 'Git error',
  github_error: 'GitHub error',
  interrupted: 'Interrupted',
  invalid_workflow: 'Workflow is invalid',
  no_active_workflow: 'Workflow is inactive',
  // reasons of runs recorded before workflows (phase 3)
  invalid_factory: 'Workflow is invalid',
  no_active_factory: 'Workflow is inactive',
  'limit:agent_timeout': 'Agent timed out',
  'limit:agent_turns': 'Turn limit reached',
  'limit:check_timeout': 'Check timed out',
  'limit:run_cost': 'Cost limit reached',
  'limit:run_duration': 'Time limit reached',
}

/** "limit:run_cost" → "Cost limit reached"; unknown reasons are humanised. */
export function failReason(reason: string | null | undefined): string {
  if (!reason) return 'Failed'
  const known = REASONS[reason]
  if (known) return known
  const text = reason.replace(/^limit:/, '').replace(/[_:-]+/g, ' ').trim()
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : 'Failed'
}

export function isMifalLabel(label: string): boolean {
  return label.toLowerCase().startsWith('mifal:')
}

const ts = (iso: string | null | undefined) => (iso ? Date.parse(iso) || 0 : 0)

// ---- the Merge column: the line, Can't merge yet, Merged ----------------------------------------------

export type MergeGroup = NonNullable<BoardCard['merge_group']>
export const MERGE_GROUP_TITLE: Record<MergeGroup, string> = { line: 'Queued', blocked: 'Can’t merge yet', merged: 'Merged' }
const GROUP_RANK: Record<MergeGroup, number> = { line: 0, blocked: 1, merged: 2 }
const groupRank = (c: BoardCard) => GROUP_RANK[c.merge_group ?? 'blocked']

/** The card waits in the merge line (or holds its turn). */
export function inMergeLine(card: BoardCard): boolean {
  return card.column === DONE && card.merge_group === 'line'
}

/** The card in turn (place 1): it can't move and nothing goes above it. */
export function inTurn(card: BoardCard): boolean {
  return inMergeLine(card) && card.merge_line_pos === 1
}

/** The cards of the line in order, as the Merge column shows them. */
export function mergeLine(board: Board): BoardCard[] {
  return sortCards(board.cards.filter(inMergeLine), 'done')
}

/** Which moves of the menu the card can do now: false = disabled (a place it already has, or above the card in turn). */
export function lineMoveStates(board: Board | undefined, number: number): { up: boolean; down: boolean; top: boolean } {
  const card = board?.cards.find((c) => c.number === number)
  const none = { up: false, down: false, top: false }
  if (!board || !card) return none
  const ok = (move: LineMove) => 'before' in lineMovePlan(board, card, { move })
  return { up: ok('up'), down: ok('down'), top: ok('top') }
}

/** Why `order` (the line, top first) breaks a stack: a sub-ticket above its base PR. Names the card that moved. */
function stackRefusal(order: BoardCard[], moved: BoardCard): string | null {
  const at = new Map(order.map((c, i) => [c.number, i]))
  for (const c of order) {
    const base = c.run?.stack_on
    if (base == null || !at.has(base) || at.get(c.number)! > at.get(base)!) continue
    return c.number === moved.number ? `Can’t go above #${base}, its base PR` : `Can’t go below #${c.number}, stacked on it`
  }
  return null
}

/** Sort order inside a column: Ready by queue position; Merge as line, Can't merge yet, Merged; everything else most
 * recently active first. */
export function sortCards(cards: BoardCard[], column: BoardColumn['kind']): BoardCard[] {
  const out = [...cards]
  if (column === 'ready') {
    out.sort((a, b) => (a.queue_pos ?? Infinity) - (b.queue_pos ?? Infinity) || a.number - b.number)
  } else if (column === 'done') {
    out.sort(
      (a, b) =>
        groupRank(a) - groupRank(b) ||
        (a.merge_line_pos ?? Infinity) - (b.merge_line_pos ?? Infinity) ||
        ts(b.updated_at) - ts(a.updated_at) || b.number - a.number,
    )
  } else {
    out.sort((a, b) => ts(b.updated_at) - ts(a.updated_at) || b.number - a.number)
  }
  return out
}

export function groupCards(board: Board): Map<string, BoardCard[]> {
  const byCol = new Map<string, BoardCard[]>()
  for (const c of board.columns) byCol.set(c.id, [])
  for (const card of board.cards) {
    const list = byCol.get(card.column)
    if (list) list.push(card)
  }
  for (const c of board.columns) byCol.set(c.id, sortCards(byCol.get(c.id) ?? [], c.kind))
  return byCol
}

export interface BacklogFilter {
  query: string
  labels: string[]
  assignees: string[]
}
export const EMPTY_FILTER: BacklogFilter = { query: '', labels: [], assignees: [] }

export function filterActiveCount(f: BacklogFilter): number {
  return f.labels.length + f.assignees.length
}

export function applyBacklogFilter(cards: BoardCard[], f: BacklogFilter): BoardCard[] {
  const q = f.query.trim().toLowerCase().replace(/^#/, '')
  if (!q && !f.labels.length && !f.assignees.length) return cards
  return cards.filter((c) => {
    if (q && !c.title.toLowerCase().includes(q) && !String(c.number).includes(q)) return false
    if (f.labels.length && !f.labels.some((l) => c.labels.includes(l))) return false
    if (f.assignees.length && !f.assignees.some((a) => c.assignees.includes(a))) return false
    return true
  })
}

/** Distinct non-mifal labels and assignees present among the cards (for the filter popover). */
export function filterOptions(cards: BoardCard[]): { labels: string[]; assignees: string[] } {
  const labels = new Set<string>()
  const assignees = new Set<string>()
  for (const c of cards) {
    for (const l of c.labels) if (!isMifalLabel(l)) labels.add(l)
    for (const a of c.assignees) assignees.add(a)
  }
  return { labels: [...labels].sort(), assignees: [...assignees].sort() }
}

// ---- actions ----------------------------------------------------------------------------

export type CardAction =
  | 'send_ready' | 'read_and_start' | 'move_backlog' | 'back_to_triage' | 'move_workflow' | 'cancel_run' | 'retry_scratch' | 'resume' | 'open_github' | 'open_run'
  | 'open_pr' | 'answer' | 'rerun_reviews' | 'mark_reviewed' | 'unmark_reviewed' | 'mark_ready' | 'close_failed' | 'retry_merge' | 'send_back' | 'one_more_round'
  | 'move_up' | 'move_down' | 'move_top' | 'model' | 'rebase_onto_base'

/** The quick "Mark reviewed" button: a finished, open PR nobody marked yet. Not for a merged PR, and not for a
 * conflicting one (it must be fixed before a review means anything). The board does not know the risk rule. */
export function canMarkReviewed(card: BoardCard): boolean {
  return !!card.run?.pr && card.run.status === 'succeeded' && card.run.kind !== 'explore' && card.state !== 'closed'
    && !card.merge_reviewed && card.merge_state !== 'merged' && card.merge_state !== 'conflict'
    && card.merge_state !== 'resolving' && card.merge_state !== 'merging'
}

/**
 * Why "Send back to Coder" is not possible for this task (a short reason), or null when it is. The server stays
 * authoritative: it answers 409 with its own reason for anything this cannot see.
 */
export function sendBackBlock(
  card: Pick<BoardCard, 'state' | 'merge_state'> & { run: Pick<CardRun, 'status' | 'kind' | 'pr'> | null },
): string | null {
  const run = card.run
  if (run && ['queued', 'running', 'waiting', 'interrupted'].includes(run.status)) return 'A run is in progress'
  if (card.merge_state === 'merging') return 'A merge is running'
  if (!run || !run.pr || run.status !== 'succeeded' || run.kind === 'explore' || run.kind === 'verify') {
    return 'No finished run with an open PR'
  }
  if (card.state === 'closed' || card.merge_state === 'merged' || run.pr.state === 'merged' || run.pr.state === 'closed') {
    return 'The PR is merged or closed'
  }
  return null
}

/** Actions that make sense for a card in its current state (menu + keyboard). */
export function availableActions(card: BoardCard, column: BoardColumn | undefined, opts: { merge?: boolean } = {}): CardAction[] {
  const out: CardAction[] = []
  const kind = column?.kind
  if (kind === 'backlog') {
    out.push('send_ready')
    // a claimed issue (e.g. just moved here) can go back to Triage; "Move to Backlog" is only useful here to hold
    // an umbrella's open sub-tickets (otherwise it would do nothing visible)
    if (card.workflow_id) {
      if (openSubTickets(card) > 0) out.push('move_backlog')
      out.push('back_to_triage')
    }
  }
  if (kind === 'ready') {
    if (card.awaiting_ok) out.push('read_and_start') // a start label on another author's ticket: it waits for your OK
    out.push('move_backlog', 'back_to_triage')
  }
  if (isFlowColumn(column)) {
    if (card.run && (card.run.status === 'running' || card.run.status === 'queued')) out.push('cancel_run')
    out.push('back_to_triage') // a started run cancelled stays the card's latest run (Failed): Backlog is only for a card not started
  }
  if (kind === 'review') {
    // runtime-driven column: answer it, or hand it back (the waiting run is cancelled)
    if (card.run?.review && !card.run.review.answered) out.push('answer')
    out.push('back_to_triage')
  }
  if (kind === 'failed') {
    out.push('retry_scratch')
    // a run that used up its review rounds replays them on resume (the server refuses): one more round instead
    const exhausted = card.run?.status === 'failed' && card.run.error?.reason === 'retries_exhausted'
    if (exhausted) out.push('one_more_round')
    else if (card.run?.status === 'failed' && card.run.error?.step) out.push('resume')
    out.push('back_to_triage')
    out.push('close_failed')
  }
  // an open PR can have its reviews redone without a new plan or code (not while a run is going, nor for failed work)
  if (card.run?.pr && (card.run.status === 'succeeded' || card.run.status === 'waiting') && card.run.kind !== 'explore' && card.state !== 'closed' && kind !== 'failed' && kind !== 'backlog') {
    out.push('rerun_reviews')
  }
  // a task with a PR can be sent back to the Coder with a note (disabled with the reason when it cannot)
  if (card.run?.pr && card.run.kind !== 'explore' && kind !== 'failed' && kind !== 'backlog' && card.state !== 'closed') {
    out.push('send_back')
  }
  // a finished task with an open PR: a person can mark it reviewed for the merge manager (when it is on)
  if (opts.merge && card.run?.pr && card.run.status === 'succeeded' && card.run.kind !== 'explore' && card.state !== 'closed' && card.merge_state !== 'merged') {
    if (card.merge_reviewed) out.push('unmark_reviewed')
    else if (card.merge_state !== 'merging') out.push('mark_reviewed') // already merging: nothing left to review
  }
  // a PR the Done step could not take out of draft: the merge manager retries, this is the way out
  if (opts.merge && card.run?.pr && card.merge_state === 'draft') out.push('mark_ready')
  // a failed merge stage: start it again for this task (the card's Retry merge)
  if (opts.merge && card.run?.pr && (card.merge_state === 'merge_failed' || card.merge_state === 'sha_mismatch')) out.push('retry_merge')
  // #1489: an open PR that still carries a merged blocker's commits: rebase it onto the base branch
  if (card.carried_from != null && card.run?.pr && card.state !== 'closed') out.push('rebase_onto_base')
  // reorder the merge line (the mobile way: drag is desktop only); the card in turn can't move
  if (opts.merge && inMergeLine(card) && !inTurn(card)) out.push('move_up', 'move_down', 'move_top')
  // another workflow can take it over (done issues stay where they finished)
  if (kind !== 'done') out.push('move_workflow')
  // #832: the Coder's model and effort (Default or the owner's pick); a finished or closed ticket has no next Coder step
  if (kind !== 'done' && card.state !== 'closed') out.push('model')
  if (card.run) out.push('open_run')
  if (card.run?.pr) out.push('open_pr')
  out.push('open_github')
  return out
}

// ---- drag & drop rules -------------------------------------------------------------------

export type DropPlan =
  | { type: 'ready'; before: number | null; reorder: boolean }
  | { type: 'retry' }
  | { type: 'merge'; before: number | null }
  | { type: 'backlog' }

export type LineMove = 'up' | 'down' | 'top'

/** Where a card goes when it moves inside the merge line: the card it goes before (null = the end), or the reason it
 * can't (`refusal`), or `noop` when it is already there. The server applies the same rules. */
export function lineMovePlan(
  board: Board,
  card: BoardCard,
  to: { move: LineMove } | { over: BoardCard | null },
): { before: number | null } | { refusal: string } | { noop: true } {
  if (!inMergeLine(card)) return { refusal: 'It is not in the line' }
  if (inTurn(card)) return { refusal: 'In turn: it can’t move' }
  const full = mergeLine(board)
  const at = full.findIndex((c) => c.number === card.number)
  const first = full.findIndex((c) => !inTurn(c)) // the highest place a card may take
  let before: number | null
  if ('move' in to) {
    if (to.move === 'top') {
      if (at === first) return { noop: true }
      before = full[first].number
    }
    else if (to.move === 'up') {
      if (at - 1 < first) return { refusal: 'Can’t go above the PR in turn' }
      before = full[at - 1].number
    } else before = full[at + 2]?.number ?? null
  } else if (to.over === null) {
    before = null // dropped on the column: the end of the line
  } else if (!inMergeLine(to.over)) {
    return { refusal: 'Only inside the line' }
  } else if (inTurn(to.over)) {
    return { refusal: 'Can’t go above the PR in turn' }
  } else if (to.over.number === card.number) {
    return { noop: true }
  } else {
    const overAt = full.findIndex((c) => c.number === to.over!.number)
    // dropping on a card below the dragged one lands after it
    before = overAt > at ? (full[overAt + 1]?.number ?? null) : to.over.number
  }
  const next = full[at + 1]?.number ?? null
  if (before === next) return { noop: true }
  const order = full.filter((c) => c.number !== card.number)
  const index = before === null ? order.length : order.findIndex((c) => c.number === before)
  order.splice(index, 0, card)
  const refusal = stackRefusal(order, card)
  return refusal ? { refusal } : { before }
}

/**
 * What dropping `card` onto `target` does. `overCard` is the card hovered inside the target (insert position
 * for Ready). Returns null when the drop is not allowed (or a no-op).
 */
export function planDrop(
  board: Board,
  card: BoardCard,
  target: BoardColumn,
  overCard: BoardCard | null,
): DropPlan | null {
  const from = board.columns.find((c) => c.id === card.column)
  if (!from) return null
  if (target.kind === 'ready') {
    if (from.kind === 'failed') return { type: 'retry' }
    if (from.kind !== 'backlog' && from.kind !== 'ready') return null
    const full = sortCards(board.cards.filter((c) => c.column === READY), 'ready')
    const others = full.filter((c) => c.number !== card.number)
    let before: number | null = null
    if (overCard && overCard.number !== card.number) {
      const idx = others.findIndex((c) => c.number === overCard.number)
      if (idx >= 0) {
        const goingDown =
          from.kind === 'ready' &&
          full.findIndex((c) => c.number === card.number) < full.findIndex((c) => c.number === overCard.number)
        // dropping on a card below the dragged one lands after it (standard sortable semantics)
        before = goingDown ? (others[idx + 1]?.number ?? null) : overCard.number
      }
    }
    if (from.kind === 'ready') {
      const at = full.findIndex((c) => c.number === card.number)
      const next = full[at + 1]?.number ?? null
      if (before === next) return null // same position
    }
    return { type: 'ready', before, reorder: from.kind === 'ready' }
  }
  if (target.kind === 'done' && from.kind === 'done') {
    const move = lineMovePlan(board, card, { over: overCard })
    return 'before' in move ? { type: 'merge', before: move.before } : null
  }
  if (target.kind === 'backlog') return from.kind === 'ready' ? { type: 'backlog' } : null
  return null
}

/** Cards of the Review column are runtime-driven: they can't be dragged out (answer them or use the menu). */
export function isDraggable(column: Pick<BoardColumn, 'kind'> | undefined, card?: BoardCard): boolean {
  // Merge: only the cards of the line that are not in turn can be reordered
  if (column?.kind === 'done' && card) return inMergeLine(card) && !inTurn(card)
  return column?.kind !== 'review' && column?.kind !== 'sandbox' && column?.kind !== 'deploying' && column?.kind !== 'verifying'
}

/** Can the card be dropped onto the `target` column at all? (drives the drop affordance). Ready is a target: start
 * (from Backlog), reorder (inside Ready) and retry (from Failed). Merge is one for a reorder of the line. Backlog is one from Ready, Failed and the flow columns (the card keeps its board). */
export function canDropOn(board: Board, card: BoardCard, target: BoardColumn): boolean {
  const from = board.columns.find((c) => c.id === card.column)
  if (!from) return false
  if (target.kind === 'ready') return from.kind === 'backlog' || from.kind === 'ready' || from.kind === 'failed'
  if (target.kind === 'done') return from.kind === 'done' && inMergeLine(card) && !inTurn(card)
  if (target.kind === 'backlog') return from.kind === 'ready'
  return false
}

const ACTIVE_RUN = ['queued', 'running', 'waiting', 'interrupted']

/** The card has a run that is queued, running, waiting or interrupted. */
export function hasActiveRun(card: BoardCard): boolean {
  return !!card.run && ACTIVE_RUN.includes(card.run.status)
}

const STATUS_WORD: Record<string, string> = { queued: 'Queued', running: 'Running', waiting: 'Waiting', interrupted: 'Interrupted' }

/** Why the `target` column refuses the dragged card, for the hover hint (null = it accepts it). */
export function dropRefusal(board: Board, card: BoardCard, target: BoardColumn): string | null {
  if (canDropOn(board, card, target)) return null
  const from = board.columns.find((c) => c.id === card.column)
  if (target.kind === 'done' && target.id === card.column) {
    return inTurn(card) ? 'In turn: it can’t move' : 'Only the cards in line can be reordered'
  }
  if (target.id === card.column) return `Already in ${target.title}`
  if (card.run && ACTIVE_RUN.includes(card.run.status) && from?.kind !== 'ready') {
    return `${STATUS_WORD[card.run.status]}: wait for it or cancel it`
  }
  if (target.kind === 'ready') return 'Only Backlog and Failed cards go to Ready'
  return `Cards move to ${target.title} on their own`
}

/** The card as the board shows it, sent as `expect` so the server can refuse a stale board. */
export function expectOf(card: BoardCard | undefined): { column: string; run_seq: number | null } | undefined {
  return card ? { column: card.column, run_seq: card.run?.seq ?? null } : undefined
}

/** The confirm text of "Return to backlog": null when nothing running is cancelled (no run, a queued Ready card, a
 * finished or failed run). */
export function returnToBacklogConfirm(card: BoardCard, column: Pick<BoardColumn, 'kind'> | undefined): string | null {
  if (!card.run || !hasActiveRun(card) || column?.kind === 'ready') return null
  const step = card.run.current[0]
  return `This cancels run ${card.run.seq} of #${card.number}${step ? ` (step ${step})` : ''}. Its branch and PR stay.`
}

// ---- optimistic updates --------------------------------------------------------------------

function recount(columns: BoardColumn[], cards: BoardCard[]): BoardColumn[] {
  const n = new Map<string, number>()
  for (const c of cards) n.set(c.column, (n.get(c.column) ?? 0) + 1)
  return columns.map((c) => ({ ...c, count: n.get(c.id) ?? 0 }))
}

/** Move a card to Ready before `before` (null = end) in the cached board. */
export function optimisticReady(board: Board, number: number, before: number | null): Board {
  const moving = board.cards.find((c) => c.number === number)
  if (!moving) return board
  const ready = sortCards(board.cards.filter((c) => c.column === READY && c.number !== number), 'ready')
  const at = before == null ? -1 : ready.findIndex((c) => c.number === before)
  if (at < 0) ready.push(moving)
  else ready.splice(at, 0, moving)
  const pos = new Map(ready.map((c, i) => [c.number, i]))
  const cards = board.cards.map((c) => {
    if (c.number === number) return { ...c, column: READY, run: null, queue_pos: pos.get(c.number) ?? null, workflow_id: board.workflow ?? c.workflow_id, needs_workflow: false }
    if (pos.has(c.number)) return { ...c, queue_pos: pos.get(c.number) ?? null }
    return c
  })
  return { ...board, cards, columns: recount(board.columns, cards) }
}

/** Move a card of the merge line before `before` (null = the end) in the cached board: the places are handed out again. */
export function optimisticMerge(board: Board, number: number, before: number | null): Board {
  const line = mergeLine(board)
  const moving = line.find((c) => c.number === number)
  if (!moving) return board
  const places = line.map((c) => c.merge_line_pos ?? 0)
  const order = line.filter((c) => c.number !== number)
  const at = before == null ? -1 : order.findIndex((c) => c.number === before)
  if (at < 0) order.push(moving)
  else order.splice(at, 0, moving)
  const next = new Map(order.map((c, i) => [c.number, { pos: places[i], after: i ? order[i - 1].number : null }]))
  const cards = board.cards.map((c) => {
    const n = next.get(c.number)
    return n ? { ...c, merge_line_pos: n.pos, merge_line_after: n.after } : c
  })
  return { ...board, cards }
}

/** Move to this board's Backlog (the server keeps the claim, cancels the runs, queues none). */
export function optimisticBacklog(board: Board, number: number): Board {
  const cards = board.cards.map((c) => (c.number === number ? { ...c, column: BACKLOG, run: null, queue_pos: null, tracking: false } : c))
  return { ...board, cards, columns: recount(board.columns, cards) }
}

/** "Back to Triage": no board now, so the card leaves this board. */
export function optimisticTriage(board: Board, number: number): Board {
  return optimisticRemove(board, number)
}

/** Open sub-tickets of an umbrella card (0 for anything else): what "Hold the N sub-tickets too" would hold. */
export function openSubTickets(card: Pick<BoardCard, 'umbrella' | 'sub_total' | 'sub_done'>): number {
  return card.umbrella ? Math.max(0, (card.sub_total ?? 0) - (card.sub_done ?? 0)) : 0
}

/** The card leaves this board (it was handed to another workflow). */
export function optimisticRemove(board: Board, number: number): Board {
  const cards = board.cards.filter((c) => c.number !== number)
  return { ...board, cards, columns: recount(board.columns, cards) }
}

/** "#12" for a blocker in this board's repo, "owner/repo#3" for another one. */
export function blockerLabel(b: BlockerRef, repo: string | null | undefined): string {
  return repo && b.repo.toLowerCase() === repo.toLowerCase() ? `#${b.number}` : `${b.repo}#${b.number}`
}

/** A card that waits for the owner: an unanswered question, a failed run, a failed or reviewable merge. */
export function needsOwner(card: BoardCard, column: BoardColumn | undefined): boolean {
  if (column?.kind === 'failed' || column?.kind === 'review') return true
  if (card.run?.review && !card.run.review.answered) return true
  if (card.run?.status === 'failed') return true
  return card.merge_state === 'merge_failed' || card.merge_state === 'sha_mismatch' || card.merge_state === 'needs_review'
}

/**
 * The column the phone board opens on: the first with a card that needs the owner, else the first with a running card,
 * else the first with any card, else Backlog.
 */
export function pickStartColumn(board: Pick<Board, 'columns'>, byColumn: Map<string, BoardCard[]>): number {
  const cols = board.columns
  const first = (pred: (cards: BoardCard[], col: BoardColumn) => boolean) =>
    cols.findIndex((c) => pred(byColumn.get(c.id) ?? [], c))
  const picks = [
    first((cards, c) => cards.some((k) => needsOwner(k, c))),
    first((cards) => cards.some((k) => k.run?.status === 'running')),
    first((cards) => cards.length > 0),
  ]
  const hit = picks.find((i) => i >= 0)
  if (hit !== undefined) return hit
  return Math.max(0, cols.findIndex((c) => c.kind === 'backlog'))
}
