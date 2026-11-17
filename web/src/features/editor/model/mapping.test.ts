import { describe, expect, it } from 'vitest'
import { sampleFactory } from './fixtures'
import { fromFlow, snap, toFlowEdges, toFlowNodes } from './mapping'

describe('mapping', () => {
  it('maps factory to React Flow nodes and edges with handles', () => {
    const f = sampleFactory()
    const nodes = toFlowNodes(f, new Set(['n_plan']), new Map([['n_code', [{ severity: 'error' as const, message: 'x' }]]]))
    expect(nodes).toHaveLength(5)
    expect(nodes.find((n) => n.id === 'n_plan')!.selected).toBe(true)
    expect(nodes.find((n) => n.id === 'n_code')!.data.severity).toBe('error')
    expect(nodes.find((n) => n.id === 'n_tests')!.data.usedOutcomes.sort()).toEqual(['fail', 'pass'])
    const edges = toFlowEdges(f, new Set(['e_5']), new Map())
    const e5 = edges.find((e) => e.id === 'e_5')!
    expect(e5).toMatchObject({ source: 'n_tests', target: 'n_code', sourceHandle: 'fail', selected: true })
  })
  it('round-trips', () => {
    const f = sampleFactory()
    const back = fromFlow(f, toFlowNodes(f, new Set(), new Map()), toFlowEdges(f, new Set(), new Map()))
    expect(back).toEqual(f)
  })
  it('snaps to the grid', () => {
    expect(snap(23)).toBe(16)
    expect(snap(25)).toBe(32)
  })
})
