import { describe, expect, it } from 'vitest'
import { brainMap, mapNote } from '../testData'
import { buildGraph } from './graph'
import { inFocus, neighbourhood } from './focus'

const n = (id: string, over = {}) => mapNote({ id, title: id, ...over })
const link = (src: string, dst: string, broken = false) => ({ src, dst, broken })

describe('neighbourhood', () => {
  const map = brainMap([n('a'), n('b'), n('c'), n('d'), n('e')], { links: [link('a', 'b'), link('b', 'c'), link('c', 'd')] })

  it('1 hop is the note and what it links to or is linked from', () => {
    expect([...neighbourhood(map, 'b', 1).ids].sort()).toEqual(['a', 'b', 'c'])
  })

  it('2 hops adds the neighbours of the neighbours', () => {
    const r = neighbourhood(map, 'a', 2)
    expect([...r.ids].sort()).toEqual(['a', 'b', 'c'])
    expect(r.dist.get('c')).toBe(2)
  })

  it('counts every kind of edge, not only links', () => {
    const m = brainMap([n('a', { sources: ['run-1'] }), n('b', { sources: ['run-1'] }), n('c', { paths: ['x.py'] }), n('d', { paths: ['x.py'] })], {
      together: [{ a: 'a', b: 'c', weight: 3 }],
    })
    expect([...neighbourhood(m, 'a', 1).ids].sort()).toEqual(['a', 'b', 'c'])
    expect([...neighbourhood(m, 'a', 2).ids].sort()).toEqual(['a', 'b', 'c', 'd'])
  })

  it('ignores broken links and an unknown note', () => {
    const m = brainMap([n('a'), n('b')], { links: [link('a', 'b', true), link('a', '?x', true)] })
    expect([...neighbourhood(m, 'a', 2).ids]).toEqual(['a'])
    expect(neighbourhood(m, 'zzz', 1).ids.size).toBe(0)
  })

  it('draws a line only when one end is closer than the last hop', () => {
    const r = neighbourhood(map, 'a', 2)
    expect(inFocus(r, 2, 'a', 'b')).toBe(true)
    expect(inFocus(r, 2, 'b', 'c')).toBe(true)
    expect(inFocus(r, 2, 'c', 'd')).toBe(false)
    expect(inFocus(neighbourhood(map, 'b', 1), 1, 'a', 'c')).toBe(false)
  })
})

describe('buildGraph in focus', () => {
  const m = brainMap([n('a', { sources: ['r'] }), n('b', { sources: ['r'] }), n('c'), n('d')], { links: [link('a', 'c'), link('c', 'd')] })

  it('shows every kind for the focused note whatever the toggles, and nothing outside its reach', () => {
    const edges = buildGraph(m, [], { id: 'a', hops: 1 }).edges
    expect(edges.map((e) => `${e.data!.kind}:${e.source}>${e.target}`).sort()).toEqual(['link:a>c', 'source:a>b'])
  })

  it('2 hops reaches the next link', () => {
    expect(buildGraph(m, [], { id: 'a', hops: 2 }).edges.map((e) => e.id)).toContain('c->d')
  })

  it('without focus the toggles decide', () => {
    expect(buildGraph(m, []).edges.map((e) => e.data!.kind)).toEqual(['link', 'link'])
  })
})
