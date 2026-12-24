import { describe, expect, it } from 'vitest'
import type { Pin } from '@/lib/api/types'
import {
  applyLabel, applyPreview, boxAnchor, briefScreenStates, demoHash, FOCUS_VIEWS, focusSearch, viewportLabel, isUnreached, parseFocusSearch, viewportOf, filterChanges, framePins, groupFindings, isFromFrame, NO_FILTERS, parsePinMessage, roundLine, SOURCE_LABEL, validReason,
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

  it('draws the changes still to do or decide at a spot, numbered like the panel (chat suggestions with a selector too)', () => {
    expect(framePins(pins).map((p) => [p.id, p.n, p.status])).toEqual([['p1', 1, 'approved'], ['p2', 2, 'proposed'], ['p3', 3, 'approved'], ['p6', 6, 'proposed']])
    expect(framePins([{ ...pin('c1'), source: 'chat' as const, selector: '' }])).toEqual([])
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
      { ...pin('d', 'proposed'), source: 'tester' },
    ]
    const ids = (f: Partial<ChangeFilters>) => filterChanges(all, { ...NO_FILTERS, ...f }).map((p) => p.id)
    expect(ids({})).toEqual(['a', 'b', 'c', 'd'])
    expect(ids({ source: 'tester' })).toEqual(['d'])
    expect(SOURCE_LABEL.tester).toBe('Tester')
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
    expect(roundLine({ id: 'r6', status: 'done', nothing_changed: true, previous: 'r5' })).toBe('Nothing changed since the last review. Apply the approved changes to make a new version.')
    expect(roundLine({ id: 'r5', status: 'running' })).toBeNull()
  })

  it('links the demo to a screen and state by their slugs', () => {
    expect(demoHash('Main screen', 'Empty list')).toBe('#screen=main-screen&state=empty-list')
    expect(demoHash('Detail')).toBe('#screen=detail')
    expect(demoHash(undefined, 'x')).toBe('')
  })
})

describe('the inspector click', () => {
  const box = { x: 10, y: 20, w: 100, h: 30, vw: 360, vh: 640 }

  it('carries the element text and its box', () => {
    expect(parsePinMessage(click({ text: 'Save it', box }))).toEqual({
      selector: '#main > div.card:nth-of-type(2)', rx: 0.25, ry: 1, label: 'Save', text: 'Save it', box,
    })
  })

  it('drops a box that is not numbers, and cuts the text', () => {
    expect(parsePinMessage(click({ box: { ...box, w: 'wide' } }))?.box).toBeUndefined()
    expect(parsePinMessage(click({ box: { ...box, vw: 0 } }))?.box).toBeUndefined()
    expect(parsePinMessage(click({ box: { ...box, x: Infinity } }))?.box).toBeUndefined()
    expect(parsePinMessage(click({ text: 'x'.repeat(500) }))?.text).toHaveLength(200)
    expect(parsePinMessage(click())?.text).toBeUndefined()
  })
})

describe('the focus view URL', () => {
  it('round-trips and leaves the defaults out', () => {
    const p = { option: 'b', version: 'v3', view: 'desktop' as const, theme: 'dark' as const, screen: 'Main screen', state: 'Empty' }
    const q = focusSearch(p)
    expect(q).toBe('?option=b&version=v3&view=desktop&theme=dark&screen=Main+screen&state=Empty')
    expect(parseFocusSearch(new URLSearchParams(q))).toEqual(p)
    expect(focusSearch({ option: 'a', version: 'v1' })).toBe('?option=a&version=v1')
    expect(focusSearch({})).toBe('')
  })

  it('falls back to the defaults on a value it does not know', () => {
    const p = parseFocusSearch(new URLSearchParams('option=../x&version=latest&view=tablet&theme=blue'))
    expect(p).toEqual({ option: '', version: '', view: 'phone', theme: 'light', screen: '', state: '' })
    expect(viewportOf('phone')).toBe('360')
    expect(viewportOf('desktop')).toBe('desktop')
  })

  it('knows the four sizes of #1377: phone, iPhone closed, iPhone open and desktop', () => {
    expect(FOCUS_VIEWS.map((v) => [v.view, v.viewport, v.width, v.height])).toEqual([
      ['phone', '360', 360, null], ['iphone-closed', 'iphone-closed', 466, 678], ['iphone-open', 'iphone-open', 951, 669], ['desktop', 'desktop', 1280, null],
    ])
    for (const v of FOCUS_VIEWS) {
      const p = parseFocusSearch(new URLSearchParams(focusSearch({ view: v.view })))
      expect(p.view).toBe(v.view)
      expect(viewportOf(p.view)).toBe(v.viewport)
    }
    expect(focusSearch({ view: 'iphone-open' })).toBe('?view=iphone-open')
    expect(viewportLabel('iphone-open', 'x')).toBe('iPhone open')
    expect(viewportLabel('iphone-closed', 'x')).toBe('iPhone closed')
    expect(viewportLabel('360', 'phone')).toBe('phone') // the older two sizes keep their words
    expect(viewportLabel('desktop', 'desktop')).toBe('desktop')
  })
})

describe('the screens of a brief', () => {
  it('lists every screen × state; a screen without states is one entry', () => {
    const md = '# T\n\n## Screens\n- **Main**: the list\n  - Empty\n  - Error\n- **Detail**: one\n- **(none)**\n\n## Goals\n- Fast\n'
    expect(briefScreenStates(md)).toEqual([
      { screen: 'Main', state: 'Empty' }, { screen: 'Main', state: 'Error' }, { screen: 'Detail', state: '' },
    ])
    expect(briefScreenStates('# T\n\n## Goals\n- x\n')).toEqual([])
  })

  it('knows which are not reached', () => {
    expect(isUnreached([{ screen: 'Main', state: 'Error' }], { screen: 'Main', state: 'Error' })).toBe(true)
    expect(isUnreached([{ screen: 'Main', state: 'Error' }], { screen: 'Main', state: '' })).toBe(false)
    expect(isUnreached(undefined, { screen: 'Main', state: '' })).toBe(false)
  })
})

describe('the inspector box position', () => {
  const frame = { left: 100, top: 50, width: 360, height: 640 }
  const page = { width: 1000, height: 800 }
  const size = { width: 288, height: 160 }

  it('sits under the element, mapped through the frame', () => {
    expect(boxAnchor({ x: 10, y: 20, w: 100, h: 30, vw: 360, vh: 640 }, frame, page, size)).toEqual({ left: 110, top: 108 })
  })

  it('follows a scaled frame, goes above when there is no room under, and stays inside the page', () => {
    const half = { left: 0, top: 0, width: 640, height: 400 } // 1280 × 800 shown at half size
    expect(boxAnchor({ x: 600, y: 100, w: 80, h: 20, vw: 1280, vh: 800 }, half, page, size)).toEqual({ left: 300, top: 68 })
    expect(boxAnchor({ x: 1200, y: 780, w: 80, h: 20, vw: 1280, vh: 800 }, { left: 0, top: 0, width: 1000, height: 800 }, page, size).left).toBe(1000 - 288 - 8)
    expect(boxAnchor({ x: 0, y: 700, w: 50, h: 90, vw: 360, vh: 800 }, { left: 0, top: 0, width: 360, height: 800 }, page, size).top).toBe(700 - 160 - 8)
  })
})
