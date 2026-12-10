import { describe, expect, it } from 'vitest'
import type { Pin } from '@/lib/api/types'
import {
  applyLabel, applyPreview, demoHash, filterChanges, framePins, groupFindings, isFromFrame, NO_FILTERS, parsePinMessage, roundLine, validReason,
  type ChangeFilters,
} from './pins'

describe('findings', () => {
  const f = (id: string, severity: Pin['severity']): Pin => ({ ...pin(id, 'proposed'), source: 'ui', severity })

  it('groups by severity, most severe first, and leaves out empty groups', () => {
    const groups = groupFindings([f('a', 'nice_to_have'), f('b', 'blocking'), f('c', 'nice_to_have'), f('d', null)])
    expect(groups.map((g) => [g.severity, g.items.map((p) => p.id)])).toEqual([
      ['blocking', ['b']], ['should_fix', ['d']], ['nice_to_have', ['a', 'c']],
    ])
    expect(groupFindings([])).toEqual([])
  })

  it('wants a one-line reason of at most 200 characters', () => {
    expect(validReason('on purpose')).toBe(true)
    expect(validReason('   ')).toBe(false)
    expect(validReason('two\nlines')).toBe(false)
    expect(validReason('x'.repeat(201))).toBe(false)
  })
})

const pin = (id: string, status: Pin['status'] = 'approved'): Pin => ({
  id, selector: '#main', rx: 0.5, ry: 0.5, text: id, status, reason: '', created_at: '', source: 'you',
})
const click = (over: Record<string, unknown> = {}) => ({ source: 'mifal-pin', type: 'pin', selector: '#main > div.card:nth-of-type(2)', rx: 0.25, ry: 1, label: 'Save', ...over })

describe('parsePinMessage', () => {
  it('accepts a pin click from the demo', () => {
    expect(parsePinMessage(click())).toEqual({ selector: '#main > div.card:nth-of-type(2)', rx: 0.25, ry: 1, label: 'Save' })
  })

  it('cuts a long label and tolerates a missing one', () => {
    expect(parsePinMessage(click({ label: 'x'.repeat(500) }))?.label).toHaveLength(80)
    expect(parsePinMessage(click({ label: undefined }))?.label).toBe('')
  })

  it.each([
    ['not an object', 'hello'], ['null', null], ['another source', click({ source: 'other' })], ['another type', click({ type: 'ready' })],
    ['no selector', click({ selector: undefined })], ['empty selector', click({ selector: '' })],
    ['a selector outside the subset', click({ selector: 'a[href^=javascript]' })],
    ['a descendant selector', click({ selector: 'div p' })], ['a script in the selector', click({ selector: '#a > script,img' })],
    ['too long', click({ selector: '#' + 'a'.repeat(400) })],
    ['rx out of range', click({ rx: 1.5 })], ['ry negative', click({ ry: -0.1 })], ['NaN position', click({ rx: Number.NaN })],
    ['a string position', click({ ry: '0.5' })],
  ])('drops %s', (_name, data) => {
    expect(parsePinMessage(data)).toBeNull()
  })
})

describe('isFromFrame', () => {
  it('only trusts the window of the studio frame', () => {
    const frame = document.createElement('iframe')
    document.body.appendChild(frame)
    expect(isFromFrame(frame.contentWindow, frame)).toBe(true)
    expect(isFromFrame(window, frame)).toBe(false)
    expect(isFromFrame(null, frame)).toBe(false)
    expect(isFromFrame(frame.contentWindow, null)).toBe(false)
    frame.remove()
  })
})

describe('pin lists', () => {
  const pins = [pin('p1'), pin('p2', 'proposed'), pin('p3'), pin('p4', 'applied'), pin('p5', 'rejected'), { ...pin('p6', 'proposed'), source: 'chat' as const }]

  it('draws the changes still to do or decide at a spot, numbered like the panel (chat suggestions have no spot)', () => {
    expect(framePins(pins).map((p) => [p.id, p.n])).toEqual([['p1', 1], ['p2', 2], ['p3', 3]])
  })

  it('counts what Apply changes would send: the approved changes only', () => {
    expect(applyPreview(pins)).toBe(2)
    expect(applyPreview([pin('p1', 'proposed'), pin('p2', 'carried')])).toBe(0)
  })

  it('labels the button with the count', () => {
    expect(applyLabel(2, false)).toBe('Apply changes (2 approved)')
    expect(applyLabel(0, true)).toBe('Apply changes (brief edit)')
    expect(applyLabel(1, true)).toBe('Apply changes (1 approved, brief edit)')
    expect(applyLabel(0, false)).toBe('Apply changes')
  })

  it('filters by source, severity, screen and status', () => {
    const all: Pin[] = [
      { ...pin('a', 'proposed'), source: 'ui', severity: 'blocking', screen: 'Main' },
      { ...pin('b', 'proposed'), source: 'ux', severity: 'nice_to_have', screen: 'Detail' },
      { ...pin('c', 'approved'), source: 'you' },
    ]
    const ids = (f: Partial<ChangeFilters>) => filterChanges(all, { ...NO_FILTERS, ...f }).map((p) => p.id)
    expect(ids({})).toEqual(['a', 'b', 'c'])
    expect(ids({ source: 'ux' })).toEqual(['b'])
    expect(ids({ severity: 'blocking' })).toEqual(['a'])
    expect(ids({ screen: 'Detail' })).toEqual(['b'])
    expect(ids({ status: 'approved' })).toEqual(['c'])
    expect(ids({ source: 'ui', status: 'approved' })).toEqual([])
  })
})

describe('round counts and the demo link', () => {
  it('says what each round did, with no running total', () => {
    expect(roundLine({ id: 'r3', status: 'done', findings: 2, bumped: 1, dropped: 0 })).toBe('Round 3: 2 new, 1 repeat (bumped), 0 dropped as decided')
    expect(roundLine({ id: 'r4', status: 'done', findings: 0, bumped: 4, dropped: 2, reopened: 1 })).toBe('Round 4: 0 new, 4 repeats (bumped), 2 dropped as decided, 1 reopened')
    expect(roundLine({ id: 'r5', status: 'done', findings: 1, bumped: 0, dropped: 0, skipped_nice: 3, no_shot: 1 }))
      .toBe('Round 5: 1 new, 0 repeats (bumped), 0 dropped as decided, 3 nice-to-haves left out, 1 named no screenshot (dropped)')
    expect(roundLine({ id: 'r6', status: 'done', nothing_changed: true, previous: 'r5' })).toBe('Nothing changed since r5: no review was needed')
    expect(roundLine({ id: 'r5', status: 'running' })).toBeNull()
  })

  it('links the demo to a screen and state by their slugs', () => {
    expect(demoHash('Main screen', 'Empty list')).toBe('#screen=main-screen&state=empty-list')
    expect(demoHash('Detail')).toBe('#screen=detail')
    expect(demoHash(undefined, 'x')).toBe('')
  })
})
