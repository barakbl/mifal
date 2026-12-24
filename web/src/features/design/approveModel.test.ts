import { describe, expect, it } from 'vitest'
import type { FinishGate, ScreenStatus, ScreensState } from '@/lib/api/types'
import { approvedTotal, cardsOf, filterCounts, matches, toApprove } from './approveModel'

const scr = (screen: string, p: Partial<ScreenStatus> = {}): ScreenStatus => ({
  screen, status: 'not reviewed', reason: '', version: '', states: [{ state: 'default', file: `${screen}.png`, reached: true, override: '' }], open_items: 0, ...p,
})
const state = (...s: ScreenStatus[]): ScreensState => ({ screens: s, version: 'v2' })
const gate = (missing: FinishGate['missing_shots']): FinishGate => ({ can_finish: false, review_version: 'v2', blockers: [], missing_shots: missing })

describe('cardsOf', () => {
  it('classifies each screen and finds the reopening version', () => {
    const cards = cardsOf(
      state(
        scr('Board'), scr('Save dialog', { reason: 'changed by v2: new layout' }), scr('Error', { status: 'approved', version: 'v1' }),
        scr('Saved searches'), scr('Print view', { status: 'not needed', reason: 'Covered by Board' }),
      ),
      gate([{ screen: 'Saved searches', state: 'error', why: 'not reached' }]),
    )
    expect(cards.map((c) => c.kind)).toEqual(['to-approve', 'reopened', 'approved', 'no-shot', 'not-needed'])
    expect(cards[1].reopenedBy).toBe('v2')
    expect(cards[0].version).toBe('v2')
    expect(cards[2].version).toBe('v1')
  })

  it('counts filters and ticks', () => {
    const cards = cardsOf(state(scr('A'), scr('B', { reason: 'changed by v3: x' }), scr('C', { status: 'not needed' })), gate([]))
    expect(filterCounts(cards)).toMatchObject({ all: 3, 'to-approve': 2, reopened: 1, 'not-needed': 1, 'no-shot': 0 })
    expect(matches(cards[2], 'not-needed')).toBe(true)
    expect(toApprove(cards, new Set())).toEqual(['A', 'B'])
    expect(toApprove(cards, new Set(['A']))).toEqual(['B'])
  })

  it('never approves a screen with approved changes that are not applied, even when it is ticked', () => {
    const cards = cardsOf(state(scr('A'), scr('B', { open_items: 3, approved_items: 3 }), scr('C', { open_items: 1 })), gate([]))
    expect(toApprove(cards, new Set(), new Set(['B', 'C']))).toEqual(['A', 'C'])
    expect(approvedTotal(cards)).toBe(3)
  })

  it('is empty without screens', () => { expect(cardsOf(undefined, undefined)).toEqual([]) })
})
