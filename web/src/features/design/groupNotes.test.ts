import { describe, expect, it } from 'vitest'
import { groupNotes } from './groupNotes'

describe('groupNotes (#1503)', () => {
  it('makes 25 equal overlaps on different pictures one line that keeps its originals', () => {
    const notes = Array.from({ length: 25 }, (_, i) => `overlap on "Picture ${i + 1}" at 360: it covers "Menu ${i}"`)
    const got = groupNotes(notes)
    expect(got).toHaveLength(1)
    expect(got[0].text).toBe('overlap: it covers … · 25 times')
    expect(got[0].items).toEqual(notes)
  })

  it('groups notes with exactly the same text and leaves single and different ones apart', () => {
    const got = groupNotes(['3 joined states split', '3 joined states split', 'one state had no ticket', 'clip on "A" at 360: x', 'overflow on "A" at 360: x'])
    expect(got.map((g) => g.items.length)).toEqual([2, 1, 1, 1])
    expect(got[0].text).toBe('3 joined states split · 2 times')
    expect(got[1].text).toBe('one state had no ticket')
  })
})
