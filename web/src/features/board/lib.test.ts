import type { BoardCard } from '@/lib/api/types'
import { describe, expect, it } from 'vitest'
import { card, makeBoard, run } from './fixtures'
import {
  applyBacklogFilter, availableActions, canDropOn, dropRefusal, EMPTY_FILTER, expectOf, failReason, filterOptions, groupCards,
  lineMovePlan, lineMoveStates, optimisticBacklog, optimisticMerge, optimisticReady, optimisticTriage, openSubTickets, pickStartColumn, planDrop, returnToBacklogConfirm,
} from './lib'

const board = makeBoard()
const col = (id: string) => board.columns.find((c) => c.id === id)!
const byNum = (n: number) => board.cards.find((c) => c.number === n)!

describe('failReason', () => {
  it('maps known reasons to plain words', () => {
    expect(failReason('retries_exhausted')).toBe('Retries exhausted')
    expect(failReason('limit:run_cost')).toBe('Cost limit reached')
    expect(failReason('set_aside')).toBe('Set aside')
    expect(failReason('limit:agent_timeout')).toBe('Agent timed out')
  })
  it('humanises unknown reasons and handles empty', () => {
    expect(failReason('limit:something_new')).toBe('Something new')
    expect(failReason('weird_reason')).toBe('Weird reason')
    expect(failReason(null)).toBe('Failed')
  })
})

describe('groupCards', () => {
  it('orders Ready by queue position and others by recency', () => {
    const g = groupCards(board)
    expect(g.get('ready')!.map((c) => c.number)).toEqual([3, 4])
    expect(g.get('backlog')!.map((c) => c.number)).toEqual([2, 1]) // newer update first
  })
})

describe('backlog filter', () => {
  const backlog = board.cards.filter((c) => c.column === 'backlog')
  it('matches title and number', () => {
    expect(applyBacklogFilter(backlog, { ...EMPTY_FILTER, query: 'dark mode' }).map((c) => c.number)).toEqual([1])
    expect(applyBacklogFilter(backlog, { ...EMPTY_FILTER, query: '#2' }).map((c) => c.number)).toEqual([2])
  })
  it('filters by label and assignee, and options skip mifal labels', () => {
    expect(applyBacklogFilter(backlog, { ...EMPTY_FILTER, labels: ['bug'] }).map((c) => c.number)).toEqual([2])
    expect(applyBacklogFilter(backlog, { ...EMPTY_FILTER, assignees: ['dana'] }).map((c) => c.number)).toEqual([1])
    expect(filterOptions(backlog)).toEqual({ labels: ['bug', 'enhancement', 'ui'], assignees: ['dana'] })
  })
})

describe('availableActions', () => {
  it('offers only valid actions per state', () => {
    expect(availableActions(byNum(1), col('backlog'))).toEqual(['send_ready', 'move_workflow', 'model', 'open_github'])
    expect(availableActions(byNum(4), col('ready'))).toEqual(['move_backlog', 'back_to_triage', 'move_workflow', 'model', 'open_github'])
    // a start label on another author's ticket waits for the OK: "Read and start" asks and starts it
    expect(availableActions({ ...byNum(4), awaiting_ok: true }, col('ready'))).toEqual(['read_and_start', 'move_backlog', 'back_to_triage', 'move_workflow', 'model', 'open_github'])
    // a claimed card already in Backlog: no no-op Move to Backlog, unless an umbrella can hold its sub-tickets
    const held = { ...byNum(1), workflow_id: 'default' }
    expect(availableActions(held, col('backlog'))).toContain('back_to_triage')
    expect(availableActions(held, col('backlog'))).not.toContain('move_backlog')
    expect(availableActions({ ...held, umbrella: true, sub_total: 3, sub_done: 0 }, col('backlog'))).toContain('move_backlog')
    expect(availableActions(byNum(5), col('node:coder'))).toEqual(['cancel_run', 'back_to_triage', 'move_workflow', 'model', 'open_run', 'open_github'])
    expect(availableActions(byNum(7), col('done'))).toEqual(['open_run', 'open_pr', 'open_github']) // nothing left for a Coder to run
    expect(availableActions(byNum(8), col('failed'))).toContain('resume')
    expect(availableActions(byNum(9), col('failed'))).not.toContain('resume') // cancelled: nothing to resume
    expect(availableActions(byNum(8), col('failed'))).toContain('close_failed')
    for (const [n, c] of [[1, 'backlog'], [4, 'ready'], [5, 'node:coder'], [7, 'done']] as const) {
      expect(availableActions(byNum(n), col(c))).not.toContain('close_failed')
    }
  })

  it('offers One more round, not Resume, for a failed run that used up its review rounds', () => {
    const failed = (reason: string) => card(8, 'failed', { run: run({ ticket: '8', status: 'failed', current: [], error: { reason, message: 'm', step: '04-coder' } }) })
    const exhausted = availableActions(failed('retries_exhausted'), col('failed'))
    expect(exhausted).toContain('one_more_round')
    expect(exhausted).toContain('retry_scratch')
    expect(exhausted).not.toContain('resume')
    const other = availableActions(failed('step_error'), col('failed'))
    expect(other).not.toContain('one_more_round')
    expect(other).toContain('resume')
  })

  it('offers Rerun reviews only for an open issue whose run succeeded or waits with a PR', () => {
    const pr = { number: 31, url: 'https://github.com/acme/widgets/pull/31' }
    const open = (status: 'succeeded' | 'waiting' | 'failed' | 'running', extra = {}) =>
      card(7, 'done', { state: 'open', run: run({ ticket: '7', status, current: [], pr, ...extra }) })
    expect(availableActions(open('succeeded'), col('done'))).toContain('rerun_reviews')
    expect(availableActions(open('waiting'), col('review'))).toContain('rerun_reviews')
    expect(availableActions(open('running'), col('node:coder'))).not.toContain('rerun_reviews')
    expect(availableActions(open('failed'), col('failed'))).not.toContain('rerun_reviews')
    expect(availableActions(open('succeeded', { pr: null }), col('done'))).not.toContain('rerun_reviews') // no PR
    expect(availableActions(open('succeeded', { kind: 'explore' }), col('done'))).not.toContain('rerun_reviews')
    expect(availableActions(byNum(7), col('done'))).not.toContain('rerun_reviews') // closed: the PR is merged
    expect(availableActions(byNum(1), col('backlog'))).not.toContain('rerun_reviews')
  })

  it('offers the reviewed mark only for a finished, open task with a PR that is not merged yet', () => {
    const pr = { number: 31, url: 'https://github.com/acme/widgets/pull/31' }
    const done = (extra: Partial<BoardCard> = {}, runExtra = {}) =>
      card(7, 'done', { state: 'open', run: run({ ticket: '7', status: 'succeeded', current: [], pr, ...runExtra }), ...extra })
    const on = { merge: true }
    expect(availableActions(done(), col('done'), on)).toContain('mark_reviewed')
    expect(availableActions(done({ merge_reviewed: true }), col('done'), on)).toContain('unmark_reviewed')
    expect(availableActions(done({ merge_reviewed: true }), col('done'), on)).not.toContain('mark_reviewed')
    expect(availableActions(done({ merge_state: 'merged' }), col('done'), on)).not.toContain('mark_reviewed')
    expect(availableActions(done({}, { pr: null }), col('done'), on)).not.toContain('mark_reviewed')
    expect(availableActions(done({}, { status: 'running' }), col('node:coder'), on)).not.toContain('mark_reviewed')
    // the merge manager is off: no reviewed mark at all
    expect(availableActions(done(), col('done'))).not.toContain('mark_reviewed')
    expect(availableActions(done({ merge_reviewed: true }), col('done'))).not.toContain('unmark_reviewed')
  })
})

describe('planDrop / canDropOn', () => {
  it('backlog → ready appends, or goes before the hovered card', () => {
    expect(planDrop(board, byNum(1), col('ready'), null)).toEqual({ type: 'ready', before: null, reorder: false })
    expect(planDrop(board, byNum(1), col('ready'), byNum(3))).toEqual({ type: 'ready', before: 3, reorder: false })
  })
  it('reorders inside Ready with sortable semantics', () => {
    // 3 dropped on 4 (below it) lands after 4 = last
    expect(planDrop(board, byNum(3), col('ready'), byNum(4))).toEqual({ type: 'ready', before: null, reorder: true })
    // 4 dropped on 3 (above) goes before 3
    expect(planDrop(board, byNum(4), col('ready'), byNum(3))).toEqual({ type: 'ready', before: 3, reorder: true })
    // no-op drops
    expect(planDrop(board, byNum(4), col('ready'), byNum(4))).toBeNull()
    expect(planDrop(board, byNum(4), col('ready'), null)).toBeNull()
  })
  it('Backlog is a drop target from Ready only (a started or failed run would show in Failed again)', () => {
    for (const c of board.cards) {
      const from = board.columns.find((x) => x.id === c.column)!
      const ok = from.kind === 'ready'
      expect(canDropOn(board, c, col('backlog'))).toBe(ok)
      expect(planDrop(board, c, col('backlog'), null)).toEqual(ok ? { type: 'backlog' } : null)
    }
  })
  it('failed → ready is a retry; everything else is refused', () => {
    expect(planDrop(board, byNum(8), col('ready'), null)).toEqual({ type: 'retry' })
    expect(planDrop(board, byNum(7), col('ready'), null)).toBeNull()
    expect(planDrop(board, byNum(1), col('done'), null)).toBeNull()
    expect(planDrop(board, byNum(5), col('node:tests'), null)).toBeNull()
    expect(canDropOn(board, byNum(1), col('done'))).toBe(false)
    expect(canDropOn(board, byNum(1), col('ready'))).toBe(true)
    expect(canDropOn(board, byNum(5), col('backlog'))).toBe(false)
  })
  it('explains why a column refuses the card', () => {
    expect(dropRefusal(board, byNum(5), col('ready'))).toBe('Running: wait for it or cancel it')
    expect(dropRefusal(board, byNum(5), col('done'))).toBe('Running: wait for it or cancel it')
    expect(dropRefusal(board, byNum(5), col('backlog'))).toBe('Running: wait for it or cancel it')
    expect(dropRefusal(board, byNum(1), col('backlog'))).toBe('Already in Backlog')
    expect(dropRefusal(board, byNum(1), col('ready'))).toBeNull()
    expect(dropRefusal(board, byNum(1), col('done'))).toBe('Cards move to Done on their own')
    expect(dropRefusal(board, byNum(7), col('ready'))).toBe('Only Backlog and Failed cards go to Ready')
  })
  it('sends the card as the board shows it', () => {
    expect(expectOf(byNum(1))).toEqual({ column: 'backlog', run_seq: null })
    expect(expectOf(byNum(5))).toEqual({ column: 'node:coder', run_seq: 1 })
    expect(expectOf(undefined)).toBeUndefined()
  })
  it('Return to backlog confirms only when it cancels a run', () => {
    expect(returnToBacklogConfirm(byNum(5), col('node:coder'))).toBe('This cancels run 1 of #5 (step Coder). Its branch and PR stay.')
    expect(returnToBacklogConfirm(byNum(3), col('ready'))).toBeNull() // queued in Ready: nothing started
    expect(returnToBacklogConfirm(byNum(4), col('ready'))).toBeNull()
    expect(returnToBacklogConfirm(byNum(8), col('failed'))).toBeNull()
    expect(returnToBacklogConfirm(byNum(1), col('backlog'))).toBeNull()
  })
})

describe('optimistic updates', () => {
  it('moves into Ready at the right position and recounts', () => {
    const b = optimisticReady(board, 1, 4)
    const ready = groupCards(b).get('ready')!.map((c) => c.number)
    expect(ready).toEqual([3, 1, 4])
    expect(b.columns.find((c) => c.id === 'ready')!.count).toBe(3)
    expect(b.columns.find((c) => c.id === 'backlog')!.count).toBe(1)
  })
  it('moves a run card back to Backlog without its run', () => {
    const b = optimisticBacklog(board, 5)
    const c = b.cards.find((x) => x.number === 5)!
    expect(c.column).toBe('backlog')
    expect(c.run).toBeNull()
  })
  it('keeps the board claim when a card goes to Backlog', () => {
    const claimed = { ...board, cards: board.cards.map((x) => (x.number === 4 ? { ...x, workflow_id: 'default' } : x)) }
    const c = optimisticBacklog(claimed, 4).cards.find((x) => x.number === 4)!
    expect(c.column).toBe('backlog')
    expect(c.workflow_id).toBe('default')
    expect(c.queue_pos).toBeNull()
  })
  it('Back to Triage removes the card from the board', () => {
    expect(optimisticTriage(board, 4).cards.some((x) => x.number === 4)).toBe(false)
  })
  it('counts the open sub-tickets of an umbrella only', () => {
    expect(openSubTickets({ umbrella: true, sub_total: 4, sub_done: 1 })).toBe(3)
    expect(openSubTickets({ umbrella: true, sub_total: 2, sub_done: 2 })).toBe(0)
    expect(openSubTickets({ sub_total: 4, sub_done: 0 })).toBe(0)
  })
  it('does not mutate the input', () => {
    const before = JSON.stringify(board)
    optimisticReady(board, 1, null)
    expect(JSON.stringify(board)).toBe(before)
  })
  it('copes with a card id that is gone', () => {
    expect(optimisticReady(board, 999, null)).toBe(board)
    const failed = card(50, 'failed', { run: run({ status: 'failed' }) })
    expect(failed.run?.status).toBe('failed')
  })
})

describe('pickStartColumn', () => {
  /** A board whose cards are exactly `cards`. */
  const pick = (cards: BoardCard[]) => {
    const b = { ...board, cards }
    return board.columns[pickStartColumn(b, groupCards(b))].id
  }
  const running = (n: number, column: string) => card(n, column, { run: run({ ticket: String(n), status: 'running' }) })

  it('prefers a card that needs the owner over an earlier running column', () => {
    expect(pick([running(1, 'node:planner'), card(2, 'done'), card(3, 'node:tests', { merge_state: 'merge_failed' })])).toBe('node:tests')
  })
  it('counts a failed run, the Failed column, a merge needing review and an unanswered question', () => {
    expect(pick([running(1, 'node:planner'), card(2, 'failed')])).toBe('failed')
    expect(pick([running(1, 'node:planner'), card(2, 'done', { run: run({ status: 'failed' }) })])).toBe('done')
    expect(pick([running(1, 'node:planner'), card(2, 'done', { merge_state: 'needs_review' })])).toBe('done')
    const review = { step_id: '05', node_name: 'Plan review', kind: 'questions' as const, since: null, questions: 2, answered: false, comment_url: null }
    expect(pick([running(1, 'node:planner'), card(2, 'node:coder', { run: run({ status: 'waiting', review }) })])).toBe('node:coder')
    expect(pick([running(1, 'node:planner'), card(2, 'node:coder', { run: run({ status: 'running', review: { ...review, answered: true } }) })])).toBe('node:planner')
  })
  it('falls back to the first running column', () => {
    expect(pick([card(1, 'backlog'), running(2, 'node:coder'), running(3, 'node:tests')])).toBe('node:coder')
  })
  it('then to the first column with any card', () => {
    expect(pick([card(1, 'done'), card(2, 'ready')])).toBe('ready')
  })
  it('opens Backlog when the board is empty', () => {
    expect(pick([])).toBe('backlog')
  })
})

describe('the Merge column', () => {
  const inLine = (n: number, pos: number, extra: Partial<BoardCard> = {}) =>
    card(n, 'done', { merge_group: 'line', merge_line_pos: pos, merge_state: 'train', ...extra })
  const mergeBoard = () =>
    makeBoard({
      cards: [
        card(30, 'done', { merge_group: 'merged', merge_state: 'merged', updated_at: '2026-11-01T00:00:00Z' }),
        card(20, 'done', { merge_group: 'blocked', merge_state: 'needs_review', merge_gate: 'Needs your review' }),
        inLine(12, 3, { run: run({ ticket: '12', status: 'succeeded', current: [], stack_on: 11 }) }),
        inLine(13, 4),
        inLine(11, 2),
        inLine(10, 1),
        card(31, 'done', { merge_group: 'merged', merge_state: 'merged', updated_at: '2026-11-10T00:00:00Z' }),
      ],
    })
  const b = mergeBoard()
  const done = col('done')
  const at = (n: number) => b.cards.find((c) => c.number === n)!

  it('sorts the line by place, then Can’t merge yet, then Merged by date', () => {
    expect(groupCards(b).get('done')!.map((c) => c.number)).toEqual([10, 11, 12, 13, 20, 31, 30])
  })
  it('lets a card in line be dragged, but not the one in turn or a blocked one', () => {
    expect(canDropOn(b, at(13), done)).toBe(true)
    expect(canDropOn(b, at(10), done)).toBe(false)
    expect(canDropOn(b, at(20), done)).toBe(false)
    expect(dropRefusal(b, at(10), done)).toBe('In turn: it can’t move')
    expect(dropRefusal(b, at(20), done)).toBe('Only the cards in line can be reordered')
  })
  it('plans a reorder inside the line with the card it goes before', () => {
    expect(planDrop(b, at(13), done, at(11))).toEqual({ type: 'merge', before: 11 })
    expect(planDrop(b, at(12), done, at(13))).toEqual({ type: 'merge', before: null }) // down onto the last: the end
    expect(planDrop(b, at(12), done, null)).toEqual({ type: 'merge', before: null }) // onto the column: the end
    expect(planDrop(b, at(13), done, at(13))).toBeNull()
    expect(planDrop(b, at(13), done, null)).toBeNull() // already last
  })
  it('refuses a drop above the card in turn, onto a blocked card, or above the base PR', () => {
    expect(planDrop(b, at(13), done, at(10))).toBeNull()
    expect(lineMovePlan(b, at(13), { over: at(10) })).toEqual({ refusal: 'Can’t go above the PR in turn' })
    expect(lineMovePlan(b, at(13), { over: at(20) })).toEqual({ refusal: 'Only inside the line' })
    expect(lineMovePlan(b, at(12), { over: at(11) })).toEqual({ refusal: 'Can’t go above #11, its base PR' })
    expect(lineMovePlan(b, at(11), { move: 'down' })).toEqual({ refusal: 'Can’t go below #12, stacked on it' })
    expect(planDrop(b, at(10), done, at(13))).toBeNull() // in turn
  })
  it('moves up, down and to the top for the menu', () => {
    expect(lineMovePlan(b, at(13), { move: 'up' })).toEqual({ before: 12 })
    expect(lineMovePlan(b, at(12), { move: 'down' })).toEqual({ before: null })
    expect(lineMovePlan(b, at(13), { move: 'top' })).toEqual({ before: 11 })
    expect(lineMovePlan(b, at(11), { move: 'up' })).toEqual({ refusal: 'Can’t go above the PR in turn' })
    expect(lineMovePlan(b, at(11), { move: 'top' })).toEqual({ noop: true })
    expect(lineMovePlan(b, at(13), { move: 'down' })).toEqual({ noop: true })
    expect(lineMoveStates(b, 13)).toEqual({ up: true, down: false, top: true })
    expect(lineMoveStates(b, 11)).toEqual({ up: false, down: false, top: false }) // 12 is stacked on it
  })
  it('moving to the top gives merge_line_after null, not the old value', () => {
    expect(at(13).merge_line_after).not.toBeNull()
    const next = optimisticMerge(b, 13, 10)
    expect(next.cards.find((c) => c.number === 13)!.merge_line_after).toBeNull()
  })
  it('offers the moves for a card in line that is not in turn, with the merge manager on', () => {
    expect(availableActions(at(13), done, { merge: true })).toEqual(expect.arrayContaining(['move_up', 'move_down', 'move_top']))
    expect(availableActions(at(10), done, { merge: true })).not.toContain('move_up')
    expect(availableActions(at(20), done, { merge: true })).not.toContain('move_up')
    expect(availableActions(at(13), done)).not.toContain('move_up')
  })
  it('reorders the cached line and hands the places out again', () => {
    const next = optimisticMerge(b, 13, 11)
    expect(groupCards(next).get('done')!.slice(0, 4).map((c) => [c.number, c.merge_line_pos])).toEqual([[10, 1], [13, 2], [11, 3], [12, 4]])
  })
})
