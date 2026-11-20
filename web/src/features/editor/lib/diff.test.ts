import { describe, expect, it } from 'vitest'
import { sampleGraph } from '../model/fixtures'
import { diffGraphs, diffMarks, withGhosts } from './diff'

describe('diffGraphs', () => {
  it('reports identical graphs as empty', () => {
    const d = diffGraphs(sampleGraph(), sampleGraph())
    expect(d.empty).toBe(true)
    expect(d.onlyMoved).toBe(false)
  })

  it('finds added and removed nodes and edges', () => {
    const base = sampleGraph()
    const next = sampleGraph()
    next.nodes = next.nodes.filter((n) => n.id !== 'n_plan')
    next.edges = next.edges.filter((e) => e.source !== 'n_plan' && e.target !== 'n_plan')
    next.nodes.push({ id: 'n_new', type: 'join', name: 'Join', position: { x: 0, y: 200 } })
    next.edges.push({ id: 'e_new', source: 'n_start', target: 'n_new', outcome: 'done', label: null, max_retries: null })
    const d = diffGraphs(base, next)
    expect(d.nodes.added.map((n) => n.id)).toEqual(['n_new'])
    expect(d.nodes.removed.map((n) => n.id)).toEqual(['n_plan'])
    expect(d.edges.added.map((e) => e.id)).toEqual(['e_new'])
    expect(d.edges.removed.map((e) => e.id).sort()).toEqual(['e_1', 'e_2'])
    expect(d.empty).toBe(false)
  })

  it('reports changed node fields (name, agent, model, check, labels)', () => {
    const base = sampleGraph()
    const next = sampleGraph()
    next.nodes = next.nodes.map((n) => {
      if (n.id === 'n_plan' && n.type === 'agent') return { ...n, name: 'Architect', agent: 'agent-x.md', model: 'opus' }
      if (n.id === 'n_tests' && n.type === 'check') return { ...n, check_id: 2 }
      if (n.id === 'n_end' && n.type === 'end') return { ...n, final_label: 'mifal:shipped' }
      return n
    })
    const d = diffGraphs(base, next)
    const byId = Object.fromEntries(d.nodes.changed.map((c) => [c.id, c.fields]))
    expect(byId.n_plan).toEqual(['agent', 'model', 'name'])
    expect(byId.n_tests).toEqual(['check_id'])
    expect(byId.n_end).toEqual(['final_label'])
    expect(d.nodes.moved).toEqual([])
  })

  it('groups position-only changes as moved, not changed', () => {
    const next = sampleGraph()
    next.nodes = next.nodes.map((n) => (n.id === 'n_code' ? { ...n, position: { x: 700, y: 40 } } : n))
    const d = diffGraphs(sampleGraph(), next)
    expect(d.nodes.changed).toEqual([])
    expect(d.nodes.moved.map((m) => m.id)).toEqual(['n_code'])
    expect(d.onlyMoved).toBe(true)
    expect(d.empty).toBe(false)
  })

  it('a node with a field change AND a move is just changed', () => {
    const next = sampleGraph()
    next.nodes = next.nodes.map((n) => (n.id === 'n_plan' ? { ...n, name: 'P', position: { x: 1, y: 1 } } : n))
    const d = diffGraphs(sampleGraph(), next)
    expect(d.nodes.changed.map((c) => c.id)).toEqual(['n_plan'])
    expect(d.nodes.moved).toEqual([])
  })

  it('reports changed edges', () => {
    const next = sampleGraph()
    next.edges = next.edges.map((e) => (e.id === 'e_5' ? { ...e, max_retries: 5, label: 'mifal:retry' } : e))
    const d = diffGraphs(sampleGraph(), next)
    expect(d.edges.changed).toHaveLength(1)
    expect(d.edges.changed[0].fields).toEqual(['label', 'max_retries'])
  })

  it('builds canvas marks and ghosts for removed items', () => {
    const next = sampleGraph()
    next.nodes = next.nodes.filter((n) => n.id !== 'n_end')
    next.edges = next.edges.filter((e) => e.target !== 'n_end')
    const d = diffGraphs(sampleGraph(), next)
    const marks = diffMarks(d)
    expect(marks.nodes.get('n_end')).toBe('removed')
    expect(marks.edges.get('e_4')).toBe('removed')
    const shown = withGhosts(next, d)
    expect(shown.nodes.some((n) => n.id === 'n_end')).toBe(true)
    expect(shown.edges.some((e) => e.id === 'e_4')).toBe(true)
  })
})
