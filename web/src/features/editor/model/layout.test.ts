import { describe, expect, it } from 'vitest'
import { sampleFactory } from './fixtures'
import { computeLayout } from './layout'

describe('computeLayout', () => {
  it('returns a grid-snapped position per node, flowing left to right', async () => {
    const f = sampleFactory()
    const pos = await computeLayout(f)
    expect(Object.keys(pos).sort()).toEqual(f.nodes.map((n) => n.id).sort())
    for (const p of Object.values(pos)) {
      expect(p.x % 16).toBe(0)
      expect(p.y % 16).toBe(0)
    }
    expect(pos.n_start.x).toBeLessThan(pos.n_plan.x)
    expect(pos.n_plan.x).toBeLessThan(pos.n_code.x)
    expect(pos.n_code.x).toBeLessThan(pos.n_tests.x)
    expect(pos.n_tests.x).toBeLessThan(pos.n_end.x)
  })
  it('copes with cycles, self loops and disconnected nodes', async () => {
    const f = sampleFactory()
    f.edges.push({ id: 'e_self', source: 'n_code', target: 'n_code', outcome: 'done', label: null, max_retries: null })
    f.nodes.push({ id: 'n_lone', type: 'end', name: 'Lone', position: { x: 5, y: 5 }, final_label: null })
    const pos = await computeLayout(f)
    expect(Object.keys(pos)).toHaveLength(6)
    expect(pos.n_start.x).toBeLessThan(pos.n_end.x)
  })
  it('handles an empty factory', async () => {
    expect(await computeLayout({ ...sampleFactory(), nodes: [], edges: [] })).toEqual({})
  })
})

import { findBackEdges } from './layout'
describe('findBackEdges', () => {
  it('finds retry loops', () => {
    expect([...findBackEdges(sampleFactory())]).toEqual(['e_5'])
  })
})
