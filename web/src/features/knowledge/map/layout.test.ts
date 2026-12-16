import { describe, expect, it } from 'vitest'
import { mapNote } from '../testData'
import { layoutMap } from './layout'
import { BOX, CLUSTERS } from './style'

const HUB = mapNote({ id: 'repos/a/b/_hub', cluster: 'hub', is_hub: true, type: 'hub' })
const many = (n: number) =>
  Array.from({ length: n }, (_, i) => mapNote({ id: `repos/a/b/${CLUSTERS[1 + (i % 5)]}/n${String(i).padStart(3, '0')}`, cluster: CLUSTERS[1 + (i % 5)] }))

function overlaps(a: { x: number; y: number; w: number; h: number }, b: { x: number; y: number; w: number; h: number }) {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
}

describe('layoutMap', () => {
  it('puts the hub in the middle', () => {
    const l = layoutMap([HUB, ...many(10)])
    const { w, h } = BOX[l.sizes[HUB.id]]
    expect(l.positions[HUB.id].x + w / 2).toBe(0)
    expect(l.positions[HUB.id].y + h / 2).toBe(0)
  })

  it('is the same for the same notes, whatever their order', () => {
    const notes = [HUB, ...many(40)]
    expect(layoutMap([...notes].reverse())).toEqual(layoutMap(notes))
  })

  it('lets a saved position win and keeps the others', () => {
    const notes = [HUB, ...many(6)]
    const auto = layoutMap(notes)
    const l = layoutMap(notes, { [notes[3].id]: { x: 7, y: -9 } })
    expect(l.positions[notes[3].id]).toEqual({ x: 7, y: -9 })
    expect(l.positions[notes[2].id]).toEqual(auto.positions[notes[2].id])
  })

  it('makes one block per type, with its count', () => {
    const l = layoutMap([HUB, ...many(10)])
    expect(l.blocks.map((b) => b.cluster)).toEqual(['how-to-run', 'gotcha', 'convention', 'decision', 'topic'])
    expect(l.blocks.reduce((s, b) => s + b.count, 0)).toBe(10)
  })

  it('does not overlap two boxes, for 300 notes', () => {
    const notes = [HUB, ...many(299)]
    const l = layoutMap(notes)
    const rects = notes.map((n) => ({ id: n.id, ...l.positions[n.id], ...BOX[l.sizes[n.id]] }))
    expect(rects).toHaveLength(300)
    for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) expect(overlaps(rects[i], rects[j])).toBe(false)
  })

  it('works with no hub and with a single note', () => {
    expect(Object.keys(layoutMap([mapNote()]).positions)).toHaveLength(1)
    expect(layoutMap([]).blocks).toEqual([])
  })

  it('treats a second hub as a note and an unknown cluster as other', () => {
    const l = layoutMap([HUB, { ...HUB, id: 'repos/a/b/x/_hub' }, mapNote({ id: 'q', cluster: 'weird' })])
    expect(l.blocks.map((b) => b.cluster)).toEqual(['note'])
    expect(l.blocks[0].count).toBe(2)
  })

  it('gives each block a height that holds its grid, for the frame drawn around it', () => {
    const notes = [HUB, ...Array.from({ length: 12 }, (_, i) => mapNote({ id: `repos/a/gotchas/n${i}`, cluster: 'gotcha', title: `n${i}` }))]
    const [block] = layoutMap(notes).blocks
    expect(block.h).toBeGreaterThan(48)
    expect(block.count).toBe(12)
  })
})

describe('layoutMap frames follow saved positions', () => {
  const notes = [HUB, ...many(12)]
  const auto = layoutMap(notes)
  const inside = (f: { x: number; y: number; w: number; h: number }, id: string, l: ReturnType<typeof layoutMap>) => {
    const p = l.positions[id]
    const b = BOX[l.sizes[id]]
    return p.x >= f.x && p.y >= f.y + 48 && p.x + b.w <= f.x + f.w && p.y + b.h <= f.y + f.h
  }
  const target = notes[3]

  it('keeps a note saved far outside the grid inside its frame', () => {
    const l = layoutMap(notes, { [target.id]: { x: 5000, y: -4000 } })
    const frame = l.blocks.find((b) => b.cluster === target.cluster)!
    for (const n of notes.filter((x) => x.cluster === target.cluster)) expect(inside(frame, n.id, l)).toBe(true)
    expect(frame.y + 48).toBeLessThanOrEqual(-4000)
    expect(frame.w).toBeGreaterThan(auto.blocks.find((b) => b.cluster === target.cluster)!.w)
  })

  it('shrinks and grows with the notes', () => {
    const a = auto.blocks.find((b) => b.cluster === target.cluster)!
    const peers = notes.filter((x) => x.cluster === target.cluster)
    const tight = Object.fromEntries(peers.map((n) => [n.id, { x: 0, y: 0 }]))
    const t = layoutMap(notes, tight).blocks.find((b) => b.cluster === target.cluster)!
    expect(t.w).toBeLessThan(a.w)
    const far = layoutMap(notes, { ...tight, [peers[0].id]: { x: 3000, y: 3000 } }).blocks.find((b) => b.cluster === target.cluster)!
    expect(far.w).toBeGreaterThan(t.w)
    expect(far.h).toBeGreaterThan(t.h)
  })

  it('leaves the other clusters and the counts alone', () => {
    const l = layoutMap(notes, { [target.id]: { x: 5000, y: -4000 } })
    for (const b of l.blocks) {
      const o = auto.blocks.find((x) => x.cluster === b.cluster)!
      expect(b.count).toBe(o.count)
      if (b.cluster !== target.cluster) expect(b).toEqual(o)
    }
    expect(layoutMap(notes, {})).toEqual(auto)
  })
})
