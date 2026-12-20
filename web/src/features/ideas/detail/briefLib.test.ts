import { describe, expect, it } from 'vitest'
import { BRIEF_SECTIONS, composeBrief, parseBrief } from './briefLib'
import { diffLines } from './briefDiff'

describe('briefLib', () => {
  it('returns the six sections in order, empty when missing', () => {
    const got = parseBrief('## Scope\nOnly the cart\n\n## Problem\nLost carts')
    expect(got.map((s) => s.heading)).toEqual([...BRIEF_SECTIONS])
    expect(got.find((s) => s.heading === 'Scope')?.text).toBe('Only the cart')
    expect(got.find((s) => s.heading === 'Risks')?.text).toBe('')
  })
  it('puts text before the first heading under Problem and keeps unknown headings', () => {
    const got = parseBrief('Plain start\n## Extra\nmore')
    expect(got[0]).toEqual({ heading: 'Problem', text: 'Plain start' })
    expect(got.at(-1)).toEqual({ heading: 'Extra', text: 'more' })
  })
  it('round-trips and leaves empty sections out', () => {
    const md = '## Problem\nA\n\n## Risks\nB'
    expect(composeBrief(parseBrief(md))).toBe(md)
  })
})

describe('diffLines', () => {
  it('marks added, removed and unchanged lines', () => {
    expect(diffLines('a\nb\nc', 'a\nc\nd')).toEqual([
      { kind: 'same', text: 'a' }, { kind: 'del', text: 'b' }, { kind: 'same', text: 'c' }, { kind: 'add', text: 'd' },
    ])
  })
  it('is all same for equal text', () => {
    expect(diffLines('x', 'x').every((l) => l.kind === 'same')).toBe(true)
  })
})
