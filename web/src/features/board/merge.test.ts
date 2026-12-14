import { describe, expect, it } from 'vitest'
import { isDecisionHold, mergeBadge } from './merge'

describe('isDecisionHold', () => {
  it('follows merge_held, not the wording of the detail', () => {
    expect(isDecisionHold({ merge_state: 'needs_review', merge_held: true, merge_detail: 'Something else' })).toBe(true)
    expect(isDecisionHold({ merge_state: 'needs_review', merge_held: false, merge_detail: 'Waiting for your approval of 1 high-risk decision' })).toBe(false)
    expect(isDecisionHold({ merge_state: 'needs_review', merge_detail: 'Waiting for your approval of 1 high-risk decision' })).toBe(true) // an older server
  })
})

describe('mergeBadge', () => {
  it('a card holding the turn is In progress and spins', () => {
    expect(mergeBadge({ merge_state: 'merging', merge_step: 'ci', merge_line_pos: 1 })).toMatchObject({ label: 'In progress', tone: 'info', busy: true })
  })
  it('a paused head is In progress without a spinner', () => {
    expect(mergeBadge({ merge_state: 'merging', merge_step: 'paused', merge_line_pos: 1 })).toMatchObject({ label: 'In progress', busy: false })
  })
  it('a waiting card is Queued · #k, muted, with the position in its accessible name', () => {
    expect(mergeBadge({ merge_state: 'merging', merge_step: 'queued', merge_line_pos: 3 })).toEqual({
      label: 'Queued · #3', tone: 'muted', busy: false, aria: 'Queued, number 3 in line',
    })
    expect(mergeBadge({ merge_state: 'merging', merge_step: 'stepped_aside', merge_line_pos: 2 }).label).toBe('Queued · #2')
    expect(mergeBadge({ merge_state: 'merging', merge_step: 'queued' }).label).toBe('Queued')
  })
  it('a stacked card is Queued · after #N from the line data or the detail', () => {
    expect(mergeBadge({ merge_state: 'train', merge_line_after: 41 }).label).toBe('Queued · after #41')
    expect(mergeBadge({ merge_state: 'train', merge_detail: 'after #7, stacked' })).toMatchObject({ label: 'Queued · after #7', busy: false, tone: 'muted' })
    expect(mergeBadge({ merge_state: 'train' }).label).toBe('Queued')
  })
  it('other states keep their label; only pending and resolving spin', () => {
    expect(mergeBadge({ merge_state: 'conflict' })).toMatchObject({ label: 'Conflict', tone: 'fail', busy: false })
    expect(mergeBadge({ merge_state: 'pending' }).busy).toBe(true)
    expect(mergeBadge({ merge_state: 'resolving' }).busy).toBe(true)
    expect(mergeBadge({ merge_state: 'needs_review', merge_reviewed: true }).label).toBe('Reviewed')
  })
})
