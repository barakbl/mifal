import { describe, expect, it } from 'vitest'
import type { ChatMessage, Pin } from '@/lib/api/types'
import { applyLabel, applyPreview, framePins, groupFindings, groupPins, isFromFrame, parsePinMessage, validReason } from './pins'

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

const pin = (id: string, status: Pin['status'] = 'open'): Pin => ({
  id, selector: '#main', rx: 0.5, ry: 0.5, text: id, status, reason: '', carried_from: null, created_at: '',
})
const msg = (id: string, over: Partial<ChatMessage> = {}): ChatMessage => ({ id, role: 'user', text: id, at: '', applied_in: null, ...over })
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
  const pins = [pin('p1'), pin('p2', 'resolved'), pin('p3'), pin('p4', 'applied'), pin('p5', 'lost')]

  it('numbers the open pins like the panel does, by position', () => {
    expect(framePins(pins).map((p) => [p.id, p.n])).toEqual([['p1', 1], ['p3', 3]])
  })

  it('groups by status', () => {
    const g = groupPins(pins)
    expect(Object.fromEntries(Object.entries(g).map(([k, v]) => [k, v.map((p) => p.id)]))).toEqual({
      open: ['p1', 'p3'], resolved: ['p2'], applied: ['p4'], lost: ['p5'], proposed: [], dismissed: [], deferred: [],
    })
  })

  it('draws findings that wait for a decision in the frame, but not dismissed ones', () => {
    const all = [pin('p1'), pin('p2', 'proposed'), pin('p3', 'dismissed'), pin('p4', 'proposed')]
    expect(framePins(all).map((p) => [p.id, p.n])).toEqual([['p1', 1], ['p2', 2], ['p4', 4]])
    expect(applyPreview(all, [])).toEqual({ pins: 1, messages: 0 }) // only an accepted finding (open) is sent
  })

  it('counts what Apply changes would send: open pins and unapplied user messages', () => {
    const messages = [msg('m1'), msg('m2', { applied_in: 'v2' }), msg('m3', { role: 'assistant' }), msg('m4')]
    expect(applyPreview(pins, messages)).toEqual({ pins: 2, messages: 2 })
    expect(applyPreview([], [])).toEqual({ pins: 0, messages: 0 })
  })

  it('labels the button with the counts', () => {
    expect(applyLabel({ pins: 2, messages: 1 }, false)).toBe('Apply changes (2 pins, 1 message)')
    expect(applyLabel({ pins: 1, messages: 0 }, false)).toBe('Apply changes (1 pin)')
    expect(applyLabel({ pins: 0, messages: 0 }, true)).toBe('Apply changes (brief edit)')
    expect(applyLabel({ pins: 0, messages: 0 }, false)).toBe('Apply changes')
  })
})
