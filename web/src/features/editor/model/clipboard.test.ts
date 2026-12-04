import { describe, expect, it } from 'vitest'
import { copySelection, pasteInto, parseClipboard, serializeClipboard } from './clipboard'
import { emptyGraph, sampleGraph } from './fixtures'

describe('clipboard', () => {
  it('copies nodes and only internal edges', () => {
    const p = copySelection(sampleGraph(), ['n_code', 'n_tests'])!
    expect(p.nodes.map((n) => n.id)).toEqual(['n_code', 'n_tests'])
    expect(p.edges.map((e) => e.id).sort()).toEqual(['e_3', 'e_5'])
    expect(copySelection(sampleGraph(), [])).toBeNull()
  })
  it('round-trips through JSON and rejects junk', () => {
    const p = copySelection(sampleGraph(), ['n_code'])!
    expect(parseClipboard(serializeClipboard(p))).toEqual(p)
    expect(parseClipboard('hello')).toBeNull()
    expect(parseClipboard('{"kind":"other"}')).toBeNull()
    expect(parseClipboard(null)).toBeNull()
  })
  it('regenerates ids, offsets positions, keeps internal edges, uniquifies names', () => {
    const f = sampleGraph()
    const p = copySelection(f, ['n_code', 'n_tests'])!
    const r = pasteInto(f, p, { x: 32, y: 32 })
    expect(r.nodeIds).toHaveLength(2)
    expect(r.nodeIds.every((id) => !f.nodes.some((n) => n.id === id))).toBe(true)
    expect(r.graph.nodes).toHaveLength(7)
    const pasted = r.graph.nodes.filter((n) => r.nodeIds.includes(n.id))
    expect(pasted.map((n) => n.name).sort()).toEqual(['Coder 2', 'Run tests 2'])
    expect(pasted.find((n) => n.name === 'Coder 2')!.position).toEqual({ x: 672, y: 32 })
    expect(r.edgeIds).toHaveLength(2)
    const newEdges = r.graph.edges.filter((e) => r.edgeIds.includes(e.id))
    for (const e of newEdges) {
      expect(r.nodeIds).toContain(e.source)
      expect(r.nodeIds).toContain(e.target)
    }
    expect(newEdges.find((e) => e.outcome === 'fail')?.max_retries).toBe(3)
    // original untouched
    expect(f.nodes).toHaveLength(5)
  })
  it('works across workflows and skips a second start', () => {
    const p = copySelection(sampleGraph(), ['n_start', 'n_plan'])!
    const target = emptyGraph()
    const r1 = pasteInto(target, p)
    expect(r1.graph.nodes.map((n) => n.type).sort()).toEqual(['agent', 'start'])
    expect(r1.graph.edges).toHaveLength(1)
    const r2 = pasteInto(r1.graph, p)
    expect(r2.skippedStart).toBe(true)
    expect(r2.graph.nodes.filter((n) => n.type === 'start')).toHaveLength(1)
    expect(r2.graph.edges).toHaveLength(1)
  })
})
