import { describe, expect, it } from 'vitest'
import { diffLines, sideBySide } from './lineDiff'

describe('diffLines', () => {
  it('marks added, removed and unchanged lines', () => {
    expect(diffLines('a\nb\nc', 'a\nc\nd')).toEqual([
      { kind: 'same', text: 'a' }, { kind: 'del', text: 'b' }, { kind: 'same', text: 'c' }, { kind: 'add', text: 'd' },
    ])
  })

  it('handles empty sides and CRLF', () => {
    expect(diffLines('', 'x\ny')).toEqual([{ kind: 'add', text: 'x' }, { kind: 'add', text: 'y' }])
    expect(diffLines('x\r\ny', '')).toEqual([{ kind: 'del', text: 'x' }, { kind: 'del', text: 'y' }])
    expect(diffLines('same\r\n', 'same\n').every((d) => d.kind === 'same')).toBe(true)
  })

  it('falls back to a full replace for a huge change', () => {
    const big = Array.from({ length: 2100 }, (_, i) => `a${i}`).join('\n')
    const other = Array.from({ length: 2100 }, (_, i) => `b${i}`).join('\n')
    const d = diffLines(big, other)
    expect(d.filter((x) => x.kind === 'del')).toHaveLength(2100)
    expect(d.filter((x) => x.kind === 'add')).toHaveLength(2100)
  })
})

describe('sideBySide', () => {
  it('puts a changed line on one row with both numbers', () => {
    const rows = sideBySide('a\nold\nc', 'a\nnew\nc')
    expect(rows.map((r) => r.kind)).toEqual(['same', 'change', 'same'])
    expect(rows[1]).toEqual({ kind: 'change', left: { n: 2, text: 'old' }, right: { n: 2, text: 'new' } })
  })

  it('leaves one side empty for an added or removed line', () => {
    const rows = sideBySide('a', 'a\nb')
    expect(rows[1]).toEqual({ kind: 'add', left: null, right: { n: 2, text: 'b' } })
    expect(sideBySide('a\nb', 'a')[1]).toEqual({ kind: 'del', left: { n: 2, text: 'b' }, right: null })
  })
})
