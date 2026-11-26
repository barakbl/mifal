import { describe, expect, it } from 'vitest'
import { canConnect, connectableOutcomes, connectableTargets, freeOutcomes } from './connection'
import { phase5Graph, sampleAgents, sampleGraph } from './fixtures'

describe('connection rules', () => {
  const f = sampleGraph()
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
    const g = sampleGraph()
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
    const g = sampleGraph()
    g.edges = g.edges.filter((e) => e.id !== 'e_5')
    expect(canConnect(g, 'n_tests', 'fail', 'n_tests').ok).toBe(true)
  })
  it('lists free outcomes and targets', () => {
    const g = sampleGraph()
    g.edges = g.edges.filter((e) => e.id !== 'e_5')
    expect(freeOutcomes(g, 'n_tests')).toEqual(['pass', 'fail'])
    const passTarget = g.edges.find((e) => e.source === 'n_tests' && e.outcome === 'pass')!.target
    expect(connectableOutcomes(g, 'n_tests', 'n_code')).toEqual(['pass', 'fail'])
    expect(connectableOutcomes(g, 'n_tests', passTarget)).toEqual(['fail'])
    expect(connectableTargets(g, 'n_tests', 'fail').length).toBe(4)
    expect(connectableTargets(g, 'n_end', 'done')).toEqual([])
  })
})

describe('phase 5 connection rules', () => {
  const agents = sampleAgents
  const f = phase5Graph()
  it('shows handles by role', () => {
    const o = (id: string, g = f) => freeOutcomes(g, id, undefined, agents)
    expect(o('n_plan')).toEqual(['done', 'research', 'ask', 'deep'])
    expect(o('n_code')).toEqual(['done', 'no_changes'])
    expect(o('n_res')).toEqual(['done'])
    expect(o('n_verify')).toEqual(['answered'])
    expect(o('n_tests')).toEqual(['pass', 'fail'])
  })
  it('resolves role-less agents like the server: reviewer when done goes to a join, else coder', () => {
    const g = sampleGraph()
    g.nodes.push({ id: 'n_a', type: 'agent', name: 'A', position: { x: 0, y: 0 }, agent: 'agent-plain.md', model: null })
    g.nodes.push({ id: 'n_j', type: 'join', name: 'J', position: { x: 0, y: 0 } })
    expect(freeOutcomes(g, 'n_a', undefined, agents)).toEqual(['done', 'no_changes'])
    g.edges.push({ id: 'e_j', source: 'n_a', target: 'n_j', outcome: 'done', label: null, max_retries: null })
    expect(freeOutcomes(g, 'n_a', undefined, agents)).toEqual(['done'])
  })
  it('keeps a handle for an outcome that is already wired', () => {
    const g = phase5Graph()
    g.nodes[2] = { ...g.nodes[2], agent: 'agent-reviewer.md' } as never
    expect(freeOutcomes(g, 'n_code', undefined, agents)).toEqual(['done', 'no_changes'])
  })
  it('research edges only go to research nodes, ask edges only to review nodes', () => {
    expect(canConnect(f, 'n_plan', 'research', 'n_code', undefined, agents).ok).toBe(false)
    expect(canConnect(f, 'n_plan', 'research', 'n_verify', undefined, agents).ok).toBe(false)
    expect(canConnect(f, 'n_plan', 'ask', 'n_end', undefined, agents).ok).toBe(false)
    expect(canConnect(f, 'n_plan', 'ask', 'n_verify', undefined, agents).ok).toBe(true)
    expect(canConnect(f, 'n_plan', 'research', 'n_res', 'e_r1', agents).ok).toBe(true)
  })
  it('research/ask need a planner, no_changes needs a coder (when roles are known)', () => {
    expect(canConnect(f, 'n_code', 'research', 'n_res', undefined, agents).ok).toBe(false)
    expect(canConnect(f, 'n_code', 'ask', 'n_ask', undefined, agents).ok).toBe(false)
    expect(canConnect(f, 'n_plan', 'no_changes', 'n_verify', undefined, agents).ok).toBe(false)
    expect(canConnect(f, 'n_code', 'no_changes', 'n_ask', undefined, agents).ok).toBe(true)
    // roles unknown: the role rules are skipped
    expect(canConnect(f, 'n_code', 'research', 'n_res').ok).toBe(true)
  })
  it('lists only legal outcomes and targets', () => {
    expect(connectableOutcomes(f, 'n_plan', 'n_res', agents)).toEqual(['done', 'deep'])  // research is already connected
    expect(connectableTargets(f, 'n_plan', 'ask', agents).map((n) => n.id).sort()).toEqual(['n_verify'])  // n_ask is already connected
    expect(connectableTargets(f, 'n_plan', 'research', agents).map((n) => n.id)).toEqual([])
  })
  it('does not offer review/research as targets for pass/fail mismatches', () => {
    expect(canConnect(f, 'n_res', 'research', 'n_res', undefined, agents).ok).toBe(false)
    expect(canConnect(f, 'n_verify', 'answered', 'n_plan', 'e_x', agents).ok).toBe(true)
  })
})
