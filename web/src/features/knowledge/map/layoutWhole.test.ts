import { describe, expect, it } from 'vitest'
import { mapNote } from '../testData'
import { BIG_REPO, layoutWhole } from './layoutWhole'
import { BOX } from './style'

const note = (repo: string, type: string, i: number) =>
  mapNote({ id: repo === 'topics' ? `topics/t${i}` : `repos/${repo}/${type}s/n${String(i).padStart(3, '0')}`, cluster: type, title: `n${i}` })
const many = (repo: string, count: number, types = ['gotcha', 'convention', 'decision']) =>
  Array.from({ length: count }, (_, i) => note(repo, types[i % types.length], i))

function overlaps(l: ReturnType<typeof layoutWhole>, notes: ReturnType<typeof many>) {
  const rects = notes.map((n) => ({ ...l.positions[n.id], ...BOX[l.sizes[n.id]] }))
  for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) {
    const a = rects[i]; const b = rects[j]
    if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) return true
  }
  return false
}

describe('layoutWhole', () => {
  it('makes one labelled block per repo, the shared topics last, with no boxes overlapping', () => {
    const notes = [...many('acme/a', 12), ...many('acme/b', 5), ...many('topics', 3, ['topic']), ...many('acme/c', 2)]
    const l = layoutWhole(notes)
    expect(l.blocks.filter((b) => b.kind === 'repo').map((b) => b.label)).toEqual(['acme/a', 'acme/b', 'acme/c', 'Shared topics'])
    expect(l.blocks.find((b) => b.label === 'acme/c')!.count).toBe(2)
    expect(Object.keys(l.positions)).toHaveLength(notes.length)
    expect(overlaps(l, notes)).toBe(false)
  })

  it('is deterministic: the same notes land in the same places whatever the input order', () => {
    const notes = [...many('acme/a', 9), ...many('acme/b', 4)]
    expect(layoutWhole([...notes].reverse())).toEqual(layoutWhole(notes))
  })

  it('a repo with few notes is a small block', () => {
    const l = layoutWhole([...many('acme/a', 40), ...many('acme/tiny', 2)])
    const [big, tiny] = ['acme/a', 'acme/tiny'].map((r) => l.blocks.find((b) => b.label === r)!)
    expect(tiny.w).toBeLessThan(big.w)
    expect(tiny.w).toBeGreaterThan(0)
  })

  it('a repo with 300 notes is split into one sub-block per type and nothing overlaps', () => {
    const notes = [...many('acme/huge', 300), ...many('acme/small', 6)]
    expect(300).toBeGreaterThan(BIG_REPO)
    const l = layoutWhole(notes)
    const subs = l.blocks.filter((b) => b.kind === 'type')
    expect(subs.map((b) => b.cluster).sort()).toEqual(['convention', 'decision', 'gotcha'])
    expect(subs.reduce((s, b) => s + b.count, 0)).toBe(300)
    expect(overlaps(l, notes)).toBe(false)
  })

  it('one repo sits in the middle', () => {
    expect(layoutWhole(many('acme/a', 3)).blocks).toHaveLength(1)
  })
})
