import { describe, expect, it } from 'vitest'
import { canConnect, connectableOutcomes, connectableTargets, freeOutcomes } from './connection'
import { sampleFactory } from './fixtures'

describe('connection rules', () => {
  const f = sampleFactory()
  it('rejects outcomes invalid for the source type', () => {
    expect(canConnect(f, 'n_code', 'pass', 'n_end').ok).toBe(false)
    expect(canConnect(f, 'n_tests', 'done', 'n_end').ok).toBe(false)
    expect(canConnect(f, 'n_code', undefined, 'n_end').ok).toBe(false)
  })
  it('allows parallel fan-out on one outcome but not the same target twice', () => {
    expect(canConnect(f, 'n_plan', 'done', 'n_end').ok).toBe(true)
    const e2 = f.edges.find((e) => e.id === 'e_2')!
    expect(canConnect(f, 'n_plan', 'done', e2.target).ok).toBe(false)
    expect(canConnect(f, 'n_plan', 'done', e2.target, 'e_2').ok).toBe(true)
  })
  it('join nodes emit pass / fail', () => {
    const g = sampleFactory()
    g.nodes.push({ id: 'n_join', type: 'join', name: 'All reviews', position: { x: 0, y: 0 } })
    expect(freeOutcomes(g, 'n_join')).toEqual(['pass', 'fail'])
    expect(canConnect(g, 'n_join', 'done', 'n_end').ok).toBe(false)
    expect(canConnect(g, 'n_join', 'pass', 'n_end').ok).toBe(true)
  })
  it('end has no outputs', () => {
    expect(canConnect(f, 'n_end', 'done', 'n_code').ok).toBe(false)
    expect(freeOutcomes(f, 'n_end')).toEqual([])
  })
  it('allows self loops and cycles', () => {
    const g = sampleFactory()
    g.edges = g.edges.filter((e) => e.id !== 'e_5')
    expect(canConnect(g, 'n_tests', 'fail', 'n_tests').ok).toBe(true)
  })
  it('lists free outcomes and targets', () => {
    const g = sampleFactory()
    g.edges = g.edges.filter((e) => e.id !== 'e_5')
    expect(freeOutcomes(g, 'n_tests')).toEqual(['pass', 'fail'])
    const passTarget = g.edges.find((e) => e.source === 'n_tests' && e.outcome === 'pass')!.target
    expect(connectableOutcomes(g, 'n_tests', 'n_code')).toEqual(['pass', 'fail'])
    expect(connectableOutcomes(g, 'n_tests', passTarget)).toEqual(['fail'])
    expect(connectableTargets(g, 'n_tests', 'fail').length).toBe(4)
    expect(connectableTargets(g, 'n_end', 'done')).toEqual([])
  })
})
