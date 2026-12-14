import { describe, expect, it } from 'vitest'
import { brainMap, mapNote } from '../testData'
import { derivedEdges, togetherStroke, type EdgeKind } from './edges'

const on = (...k: EdgeKind[]) => new Set<EdgeKind>(k)
const map = brainMap(
  [
    mapNote({ id: 'a', sources: ['run-1'], paths: ['x/y.py'] }),
    mapNote({ id: 'b', sources: ['run-1'], paths: ['x/y.py'] }),
    mapNote({ id: 'c', sources: ['run-1', 'run-2'], paths: [] }),
    mapNote({ id: 'd', sources: ['run-2'] }),
  ],
  { together: [{ a: 'b', b: 'a', weight: 5 }, { a: 'a', b: 'b', weight: 5 }, { a: 'a', b: 'c', weight: 1 }, { a: 'a', b: 'zzz', weight: 9 }] },
)

describe('derivedEdges', () => {
  it('draws nothing while every derived kind is off', () => expect(derivedEdges(map, on('link'))).toEqual([]))
  it('chains the notes of one source run, and of one code path', () => {
    const src = derivedEdges(map, on('source')).map((e) => [e.a, e.b])
    expect(src).toEqual([['a', 'b'], ['b', 'c'], ['c', 'd']])
    expect(derivedEdges(map, on('paths')).map((e) => [e.a, e.b])).toEqual([['a', 'b']])
  })
  it('takes used-together from the payload without duplicate or outside pairs', () => {
    const t = derivedEdges(map, on('together'))
    expect(t.map((e) => [e.a, e.b, e.weight])).toEqual([['a', 'b', 5], ['a', 'c', 1]])
  })
  it('makes the stroke thicker with more use', () => {
    expect(togetherStroke(5, 5)).toBeGreaterThan(togetherStroke(1, 5))
    expect(togetherStroke(1, 5)).toBe(1.5)
  })
})
