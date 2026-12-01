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
  invalid_output: 'An agent returned no usable output',
  cancelled: 'Cancelled',
  no_changes: 'No changes to deliver',
  verify_failed: 'Prod verify failed',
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

/** Sort order inside a column: Ready by queue position; everything else most recently active first. */
export function sortCards(cards: BoardCard[], column: BoardColumn['kind']): BoardCard[] {
  const out = [...cards]
  if (column === 'ready') {
    out.sort((a, b) => (a.queue_pos ?? Infinity) - (b.queue_pos ?? Infinity) || a.number - b.number)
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
  | 'send_ready' | 'move_backlog' | 'move_workflow' | 'cancel_run' | 'retry_scratch' | 'resume' | 'open_github' | 'open_run'
  | 'open_pr' | 'answer' | 'rerun_reviews' | 'mark_reviewed' | 'unmark_reviewed' | 'close_failed' | 'retry_merge' | 'send_back'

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
    // a claimed issue (e.g. just moved here) can be handed back to every backlog
    if (card.workflow_id) out.push('move_backlog')
  }
  if (kind === 'ready') out.push('move_backlog')
  if (isFlowColumn(column)) {
    if (card.run && (card.run.status === 'running' || card.run.status === 'queued')) out.push('cancel_run')
    out.push('move_backlog')
  }
  if (kind === 'review') {
    // runtime-driven column: answer it, or hand it back (the waiting run is cancelled)
    if (card.run?.review && !card.run.review.answered) out.push('answer')
    out.push('move_backlog')
  }
  if (kind === 'failed') {
    out.push('retry_scratch')
    if (card.run?.status === 'failed' && card.run.error?.step) out.push('resume')
    out.push('move_backlog')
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
  // a failed merge stage: start it again for this task (the card's Retry merge)
  if (opts.merge && card.run?.pr && (card.merge_state === 'merge_failed' || card.merge_state === 'sha_mismatch')) out.push('retry_merge')
  // another workflow can take it over (done issues stay where they finished)
  if (kind !== 'done') out.push('move_workflow')
  if (card.run) out.push('open_run')
  if (card.run?.pr) out.push('open_pr')
  out.push('open_github')
  return out
}

// ---- drag & drop rules -------------------------------------------------------------------

export type DropPlan =
  | { type: 'ready'; before: number | null; reorder: boolean }
  | { type: 'retry' }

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
  return null // Backlog is never a drop target: "Return to backlog" is a card action
}

/** Cards of the Review column are runtime-driven: they can't be dragged out (answer them or use the menu). */
export function isDraggable(column: Pick<BoardColumn, 'kind'> | undefined): boolean {
  return column?.kind !== 'review' && column?.kind !== 'deploying' && column?.kind !== 'verifying'
}

/** Can the card be dropped onto the `target` column at all? (drives the drop affordance). Only Ready is a target:
 * start (from Backlog), reorder (inside Ready) and retry (from Failed). Backlog never is. */
export function canDropOn(board: Board, card: BoardCard, target: BoardColumn): boolean {
  const from = board.columns.find((c) => c.id === card.column)
  if (!from) return false
  if (target.kind === 'ready') return from.kind === 'backlog' || from.kind === 'ready' || from.kind === 'failed'
  return false
}

const ACTIVE_RUN = ['queued', 'running', 'waiting', 'interrupted']

/** The card has a run that is queued, running, waiting or interrupted. */
export function hasActiveRun(card: BoardCard): boolean {
  return !!card.run && ACTIVE_RUN.includes(card.run.status)
}

const STATUS_WORD: Record<string, string> = { queued: 'Queued', running: 'Running', waiting: 'Waiting', interrupted: 'Interrupted' }

/** Why the `target` column refuses the dragged card, for the hover hint (null = it accepts it). Backlog has no hint:
 * it is not a drop target at all. */
export function dropRefusal(board: Board, card: BoardCard, target: BoardColumn): string | null {
  if (target.kind === 'backlog' || canDropOn(board, card, target)) return null
  const from = board.columns.find((c) => c.id === card.column)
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

export function optimisticBacklog(board: Board, number: number): Board {
  const cards = board.cards.map((c) => (c.number === number ? { ...c, column: BACKLOG, run: null, queue_pos: null, workflow_id: null } : c))
  return { ...board, cards, columns: recount(board.columns, cards) }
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
