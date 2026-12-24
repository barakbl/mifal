import { describe, expect, it } from 'vitest'
import type { FinishGate, ScreenStatus, ScreensState } from '@/lib/api/types'
import { approvedTotal, approveNotice, cardsOf, failLine, filterCounts, matches, statesWithoutShot, toApprove } from './approveModel'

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

describe('a version with no screenshots (#1410)', () => {
  const unreached = (screen: string, p: Partial<ScreenStatus> = {}) => scr(screen, { states: [{ state: 'Empty', file: '', reached: false, override: '' }], ...p })
  const shots = (shots_status: ScreensState['shots_status'], ...s: ScreenStatus[]): ScreensState => ({ ...state(...s), shots_status, shots_error: '', reviewed: false, review_running: false, review_error: '' })

  it('is never "to approve", whatever the gate says, but an approved screen stays approved', () => {
    for (const status of ['none', 'running', 'failed', 'unavailable'] as const) {
      const cards = cardsOf(shots(status, unreached('Board'), unreached('Save dialog', { reason: 'changed by v2: x' }), unreached('Done', { status: 'approved', version: 'v1' })), gate([]))
      expect(cards.map((c) => c.kind)).toEqual(['no-shot', 'no-shot', 'approved'])
      expect(toApprove(cards, new Set())).toEqual([])
    }
  })

  it('with screenshots the gate decides, and a server that says nothing is trusted as before', () => {
    expect(cardsOf(shots('ok', scr('Board')), gate([])).map((c) => c.kind)).toEqual(['to-approve'])
    expect(cardsOf(state(unreached('Board')), gate([])).map((c) => c.kind)).toEqual(['to-approve'])
  })

  it('counts the states without a screenshot: the gate with screenshots, the unsettled screens without', () => {
    const none = shots('none', unreached('A'), unreached('B', { states: [{ state: 'x', file: '', reached: false, override: 'not needed' }, { state: 'y', file: '', reached: false, override: '' }] }), unreached('C', { status: 'approved' }))
    expect(statesWithoutShot(none, gate([]))).toBe(2)
    expect(statesWithoutShot(shots('ok', scr('A')), gate([{ screen: 'A', state: 'x', why: '' }]))).toBe(1)
    expect(statesWithoutShot(undefined, undefined)).toBe(0)
  })
})

describe('approveNotice', () => {
  const base = (p: Partial<ScreensState> = {}): ScreensState => ({
    version: 'v1', screens: [scr('Board')], shots_status: 'ok', shots_error: '', reviewed: true, review_running: false, review_error: '', ...p,
  })

  it('says nothing when the option was reviewed and the screenshots are there, or the server does not say', () => {
    expect(approveNotice(base())).toBeNull()
    expect(approveNotice({ version: 'v1', screens: [scr('Board')] })).toBeNull()
    expect(approveNotice(undefined)).toBeNull()
  })

  it('says nothing when every screen is settled', () => {
    expect(approveNotice(base({ reviewed: false, screens: [scr('A', { status: 'approved' }), scr('B', { status: 'not needed' })] }))).toBeNull()
  })

  it('never reviewed, screenshots there: advise the review, Approve all stays on', () => {
    expect(approveNotice(base({ reviewed: false }))).toMatchObject({ unreviewed: true, shots: 'ok', offReason: null, reviewRunning: false })
  })

  it('a review that is running turns Approve all off with that reason', () => {
    const n = approveNotice(base({ reviewed: false, review_running: true, shots_status: 'running' }))
    expect(n).toMatchObject({ reviewRunning: true })
    expect(n?.offReason).toMatch(/review is running/i)
  })

  it('screenshots being taken turn Approve all off, and it says so', () => {
    const n = approveNotice(base({ shots_status: 'running' }))
    expect(n).toMatchObject({ shots: 'taking', unreviewed: false })
    expect(n?.offReason).toMatch(/Taking the screenshots/)
  })

  it('no screenshots, a failed pass and a missing browser each give their reason', () => {
    expect(approveNotice(base({ shots_status: 'none' }))).toMatchObject({ shots: 'missing', shotsReason: 'There are no screenshots yet.' })
    expect(approveNotice(base({ shots_status: 'failed', shots_error: 'the browser crashed' }))?.shotsReason).toBe('Taking the screenshots failed: the browser crashed')
    const n = approveNotice(base({ shots_status: 'unavailable', shots_error: 'Chromium is not installed' }))
    expect(n?.shotsReason).toBe('The screenshots are not available: Chromium is not installed')
    expect(n?.offReason).toMatch(/Run the review or take the screenshots/)
  })

  it('carries the error of a review that failed', () => {
    expect(approveNotice(base({ reviewed: false, review_error: 'no screenshots to review' }))?.reviewError).toBe('no screenshots to review')
  })
})

describe('failLine', () => {
  const p = { done: 0, total: 6, failed: 'Experiment list' }
  it("puts the server's message in the line, without the screen's name twice", () => {
    expect(failLine({ ...p, message: 'Experiment list has no screenshots yet: run the review first, or take the screenshots' }))
      .toBe('Approved 0 of 6. Experiment list has no screenshots yet: run the review first, or take the screenshots.')
  })
  it('names the screen when the message does not', () => {
    expect(failLine({ ...p, done: 2, message: 'apply or reject the approved changes for this screen first' }))
      .toBe('Approved 2 of 6. “Experiment list”: apply or reject the approved changes for this screen first.')
  })
  it('falls back to the old text when there is no message, and is empty when nothing failed', () => {
    expect(failLine({ ...p, message: '' })).toBe('Approved 0 of 6. “Experiment list” failed: fix it, then approve the rest.')
    expect(failLine({ done: 3, total: 3, failed: null, message: '' })).toBe('')
  })
})
