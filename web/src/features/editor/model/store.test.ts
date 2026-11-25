import { describe, expect, it } from 'vitest'
import { phase5Graph, sampleAgents, sampleGraph } from './fixtures'
import { createEditorStore } from './store'
import { suggestName } from './ids'

const mk = () => {
  let t = 1000
  const clock = { now: () => t, advance: (ms: number) => { t += ms } }
  return { store: createEditorStore(sampleGraph(), clock.now), clock }
}

describe('ids', () => {
  it('suggests unique names', () => {
    expect(suggestName('Agent', [])).toBe('Agent')
    expect(suggestName('Agent', ['Agent'])).toBe('Agent 2')
    expect(suggestName('Agent', ['agent', 'Agent 2'])).toBe('Agent 3')
  })
})

describe('editor store: feedback_target', () => {
  it('sets and clears feedback_target on the start node, undoably', () => {
    const { store } = mk()
    store.getState().updateNode('n_start', { feedback_target: 'n_code' })
    const start = () => store.getState().graph.nodes.find((n) => n.id === 'n_start')
    expect(start()).toMatchObject({ feedback_target: 'n_code' })
    store.getState().updateNode('n_start', { feedback_target: null })
    expect(start()).toMatchObject({ feedback_target: null })
    store.getState().undo()
    expect(start()).toMatchObject({ feedback_target: 'n_code' })
    // not a field of agent nodes
    store.getState().updateNode('n_code', { feedback_target: 'n_plan' })
    expect(store.getState().graph.nodes.find((n) => n.id === 'n_code')).not.toHaveProperty('feedback_target')
  })
})

describe('editor store', () => {
  it('adds nodes with unique ids/names and selects them', () => {
    const { store } = mk()
    const a = store.getState().addNode('agent', { x: 10, y: 20 })
    const b = store.getState().addNode('agent', { x: 10, y: 20 })
    const s = store.getState()
    expect(a).toMatch(/^n_[a-z0-9]{6}$/)
    expect(s.graph.nodes.find((n) => n.id === a)!.name).toBe('Agent')
    expect(s.graph.nodes.find((n) => n.id === b)!.name).toBe('Agent 2')
    expect(new Set(s.graph.nodes.map((n) => n.name)).size).toBe(s.graph.nodes.length)
    expect(s.selection.nodes).toEqual([b])
    expect(s.dirty).toBe(true)
  })

  it('updates, moves and deletes nodes (removing their edges)', () => {
    const { store } = mk()
    store.getState().updateNode('n_plan', { name: 'Plan', agent: 'agent-x.md' })
    expect(store.getState().graph.nodes[1]).toMatchObject({ name: 'Plan', agent: 'agent-x.md' })
    store.getState().updateNode('n_plan', { check_id: 5 } as never) // irrelevant key ignored
    expect('check_id' in store.getState().graph.nodes[1]).toBe(false)
    store.getState().moveNodes({ n_plan: { x: 1, y: 2 } })
    expect(store.getState().graph.nodes[1].position).toEqual({ x: 1, y: 2 })
    store.getState().deleteNodes(['n_code'])
    const f = store.getState().graph
    expect(f.nodes.find((n) => n.id === 'n_code')).toBeUndefined()
    expect(f.edges.map((e) => e.id)).toEqual(['e_1', 'e_4'])
  })

  it('connects with rules and picks a free outcome by default', () => {
    const { store } = mk()
    const e2 = store.getState().graph.edges.find((e) => e.id === 'e_2')!
    expect(store.getState().connect('n_plan', 'done', e2.target).ok).toBe(false) // same edge twice
    expect(store.getState().connect('n_plan', 'done', 'n_end').ok).toBe(true) // parallel fan-out
    store.getState().deleteEdges(['e_5'])
    const r = store.getState().connect('n_tests', undefined, 'n_plan')
    expect(r.ok).toBe(true)
    const e = store.getState().graph.edges.find((x) => x.id === r.edgeId)!
    expect(e.outcome).toBe('fail')
    expect(store.getState().selection.edges).toEqual([r.edgeId])
    expect(store.getState().connect('n_end', 'done', 'n_plan').ok).toBe(false)
  })

  it('updates edges, validating outcome changes', () => {
    const { store } = mk()
    expect(store.getState().updateEdge('e_5', { outcome: 'done' }).ok).toBe(false) // checks emit pass / fail only
    expect(store.getState().updateEdge('e_5', { label: 'x', max_retries: 5 }).ok).toBe(true)
    expect(store.getState().graph.edges.find((e) => e.id === 'e_5')).toMatchObject({ label: 'x', max_retries: 5 })
    store.getState().deleteEdges(['e_4'])
    expect(store.getState().updateEdge('e_5', { outcome: 'pass' }).ok).toBe(true)
    expect(store.getState().reconnect('e_5', { target: 'n_end' }).ok).toBe(true)
  })

  it('deletes the selection', () => {
    const { store } = mk()
    store.getState().setSelection({ nodes: ['n_code'], edges: ['e_1'] })
    store.getState().deleteSelection()
    const f = store.getState().graph
    expect(f.nodes).toHaveLength(4)
    expect(f.edges.map((e) => e.id)).toEqual(['e_4'])
    expect(store.getState().selection).toEqual({ nodes: [], edges: [] })
  })

  it('duplicates and pastes', () => {
    const { store } = mk()
    store.getState().setSelection({ nodes: ['n_code', 'n_tests'], edges: [] })
    const payload = store.getState().copySelection()!
    const r = store.getState().duplicateSelection()!
    expect(r.nodeIds).toHaveLength(2)
    expect(store.getState().selection.nodes).toEqual(r.nodeIds)
    store.getState().paste(payload, { x: 64, y: 64 })
    expect(store.getState().graph.nodes).toHaveLength(9)
  })

  describe('history', () => {
    it('undoes and redoes discrete mutations and tracks dirty vs saved', () => {
      const { store } = mk()
      expect(store.getState().canUndo()).toBe(false)
      store.getState().addNode('end', { x: 0, y: 0 })
      store.getState().deleteNodes(['n_end'])
      expect(store.getState().past).toHaveLength(2)
      expect(store.getState().undo()).toBe(true)
      expect(store.getState().graph.nodes.some((n) => n.id === 'n_end')).toBe(true)
      expect(store.getState().undo()).toBe(true)
      expect(store.getState().graph).toEqual(sampleGraph())
      expect(store.getState().dirty).toBe(false)
      expect(store.getState().undo()).toBe(false)
      expect(store.getState().redo()).toBe(true)
      expect(store.getState().dirty).toBe(true)
      store.getState().redo()
      expect(store.getState().redo()).toBe(false)
    })

    it('a new edit clears the redo stack', () => {
      const { store } = mk()
      store.getState().addNode('end', { x: 0, y: 0 })
      store.getState().undo()
      expect(store.getState().canRedo()).toBe(true)
      store.getState().addNode('agent', { x: 0, y: 0 })
      expect(store.getState().canRedo()).toBe(false)
    })

    it('coalesces a drag into one entry until endGesture', () => {
      const { store } = mk()
      for (let i = 1; i <= 20; i++) store.getState().moveNodes({ n_plan: { x: i, y: i } })
      expect(store.getState().past).toHaveLength(1)
      store.getState().endGesture()
      store.getState().moveNodes({ n_plan: { x: 100, y: 100 } })
      expect(store.getState().past).toHaveLength(2)
      store.getState().undo()
      expect(store.getState().graph.nodes[1].position).toEqual({ x: 20, y: 20 })
      store.getState().undo()
      expect(store.getState().graph.nodes[1].position).toEqual({ x: 320, y: 0 })
    })

    it('coalesces keystroke bursts within the window, splits after a pause', () => {
      const { store, clock } = mk()
      for (const v of ['P', 'Pl', 'Pla', 'Plan']) {
        store.getState().updateNode('n_plan', { name: v }, { coalesce: true })
        clock.advance(200)
      }
      expect(store.getState().past).toHaveLength(1)
      clock.advance(2000)
      store.getState().updateNode('n_plan', { name: 'Plan B' }, { coalesce: true })
      expect(store.getState().past).toHaveLength(2)
      store.getState().undo()
      expect(store.getState().graph.nodes[1].name).toBe('Plan')
      store.getState().undo()
      expect(store.getState().graph.nodes[1].name).toBe('Planner')
    })

    it('different fields do not coalesce together', () => {
      const { store } = mk()
      store.getState().updateNode('n_plan', { name: 'A' }, { coalesce: true })
      store.getState().updateNode('n_code', { name: 'B' }, { coalesce: true })
      expect(store.getState().past).toHaveLength(2)
    })

    it('prunes selection after undo of an add', () => {
      const { store } = mk()
      store.getState().addNode('agent', { x: 0, y: 0 })
      expect(store.getState().selection.nodes).toHaveLength(1)
      store.getState().undo()
      expect(store.getState().selection.nodes).toHaveLength(0)
    })

    it('caps history', () => {
      const { store } = mk()
      for (let i = 0; i < 130; i++) store.getState().addNode('end', { x: i, y: 0 })
      expect(store.getState().past.length).toBe(100)
    })
  })

  describe('lifecycle', () => {
    it('markSaved resets dirty; replaceGraph keeps baseline and clears history', () => {
      const { store } = mk()
      store.getState().addNode('end', { x: 0, y: 0 })
      store.getState().markSaved()
      expect(store.getState().dirty).toBe(false)
      store.getState().replaceGraph(sampleGraph())
      expect(store.getState().dirty).toBe(true)
      expect(store.getState().past).toHaveLength(0)
    })
    it('applyGraph is one undoable edit, marks dirty, and is ignored when read-only', () => {
      const { store } = mk()
      const next = { ...sampleGraph(), nodes: sampleGraph().nodes.slice(0, 2), edges: [] }
      store.getState().applyGraph(next)
      expect(store.getState().graph.nodes).toHaveLength(2)
      expect(store.getState().dirty).toBe(true)
      expect(store.getState().past).toHaveLength(1)
      store.getState().undo()
      expect(store.getState().graph.nodes).toHaveLength(sampleGraph().nodes.length)
      const ro = createEditorStore(sampleGraph(), Date.now, { readOnly: true })
      ro.getState().applyGraph(next)
      expect(ro.getState().graph.nodes).toHaveLength(sampleGraph().nodes.length)
    })
    it('applyPositions is one undo step', () => {
      const { store } = mk()
      store.getState().applyPositions({ n_plan: { x: 16, y: 16 }, n_code: { x: 32, y: 32 } })
      expect(store.getState().past).toHaveLength(1)
    })
  })
})

describe('editor store: read-only', () => {
  it('ignores every edit but still tracks selection', () => {
    const store = createEditorStore(sampleGraph(), Date.now, { readOnly: true })
    const s = store.getState()
    s.addNode('end', { x: 0, y: 0 })
    s.moveNodes({ n_plan: { x: 5, y: 5 } })
    s.deleteNodes(['n_plan'])
    s.updateNode('n_plan', { name: 'x' })
    s.updateEdge('e_5', { label: 'x' })
    expect(store.getState().graph).toEqual(sampleGraph())
    expect(store.getState().dirty).toBe(false)
    s.selectNode('n_plan')
    expect(store.getState().selection.nodes).toEqual(['n_plan'])
  })
})

describe('phase 5 nodes', () => {
  it('creates research and review nodes with contract defaults', () => {
    const { store } = mk()
    const r = store.getState().addNode('research', { x: 0, y: 0 })
    const v = store.getState().addNode('review', { x: 0, y: 0 })
    const g = store.getState().graph
    expect(g.nodes.find((n) => n.id === r)).toMatchObject({
      type: 'research', name: 'Research', agent: null, model: 'claude-opus-5-5', effort: 'high', max_agents: 10, max_rounds: 2, allow_curl: false,
    })
    expect(g.nodes.find((n) => n.id === v)).toMatchObject({ type: 'review', name: 'User review', instructions: null })
  })
  it('patches research fields, and effort on an agent that has none yet', () => {
    const { store } = mk()
    const r = store.getState().addNode('research', { x: 0, y: 0 })
    store.getState().updateNode(r, { max_agents: 3, max_rounds: 5, allow_curl: true, effort: null })
    expect(store.getState().graph.nodes.find((n) => n.id === r)).toMatchObject({ max_agents: 3, max_rounds: 5, allow_curl: true, effort: null })
    expect(store.getState().graph.nodes.find((n) => n.id === 'n_code')).not.toHaveProperty('effort')
    store.getState().updateNode('n_code', { effort: 'xhigh' })
    expect(store.getState().graph.nodes.find((n) => n.id === 'n_code')).toMatchObject({ effort: 'xhigh' })
    store.getState().undo()
    expect(store.getState().graph.nodes.find((n) => n.id === 'n_code')).not.toHaveProperty('effort')
  })
  it('applies the role rules in connect() once agents are known', () => {
    const store = createEditorStore(phase5Graph())
    store.getState().setAgents(sampleAgents)
    const res = store.getState().addNode('research', { x: 0, y: 0 })
    expect(store.getState().connect('n_code', 'research', res).ok).toBe(false)
    expect(store.getState().connect('n_plan', 'research', 'n_code').ok).toBe(false)
    expect(store.getState().connect('n_plan', 'research', res).ok).toBe(true)
    const r2 = store.getState().connect(res, undefined, 'n_plan')
    expect(r2.ok).toBe(true)
    expect(store.getState().graph.edges.find((e) => e.id === r2.edgeId)?.outcome).toBe('done')
  })
  it('copies and pastes the new nodes', () => {
    const store = createEditorStore(phase5Graph())
    store.getState().setSelection({ nodes: ['n_res', 'n_ask'], edges: [] })
    const out = store.getState().paste(store.getState().copySelection()!)!
    const pasted = store.getState().graph.nodes.filter((n) => out.nodeIds.includes(n.id))
    expect(pasted.map((n) => n.type).sort()).toEqual(['research', 'review'])
    expect(pasted.find((n) => n.type === 'research')).toMatchObject({ max_agents: 10, name: 'Research 2' })
  })
})

describe('agent node allow_curl', () => {
  it('keeps the flag on updateNode, and an agent node without the field loads', () => {
    const store = createEditorStore(sampleGraph())
    const id = store.getState().graph.nodes.find((n) => n.type === 'agent')!.id
    expect(store.getState().graph.nodes.find((n) => n.id === id)).not.toHaveProperty('allow_curl')
    store.getState().updateNode(id, { allow_curl: true })
    expect(store.getState().graph.nodes.find((n) => n.id === id)).toMatchObject({ allow_curl: true })
    store.getState().updateNode(id, { allow_curl: false })
    expect(store.getState().graph.nodes.find((n) => n.id === id)).toMatchObject({ allow_curl: false })
  })
})
