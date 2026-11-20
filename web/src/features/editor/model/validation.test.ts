import { describe, expect, it } from 'vitest'
import { sampleGraph, emptyGraph } from './fixtures'
import { countIssues, issueIndex, validateGraph } from './validation'

const checks = [{ id: 1, missing: false }, { id: 2, missing: true }]
const codes = (f = sampleGraph(), ctx = { checks }) => validateGraph(f, ctx).map((i) => i.code)

describe('validateGraph', () => {
  it('passes a valid graph', () => {
    expect(validateGraph(sampleGraph(), { checks })).toEqual([])
  })

  it('requires exactly one start', () => {
    const none = sampleGraph()
    none.nodes = none.nodes.filter((n) => n.type !== 'start')
    none.edges = none.edges.filter((e) => e.source !== 'n_start')
    expect(codes(none)).toContain('no-start')
    const two = sampleGraph()
    two.nodes.push({ id: 'n_s2', type: 'start', name: 'Start 2', position: { x: 0, y: 99 }, trigger_label: 'x' })
    const issues = validateGraph(two, { checks }).filter((i) => i.code === 'multiple-start')
    expect(issues.map((i) => i.nodeId).sort()).toEqual(['n_s2', 'n_start'])
    expect(issues[0].severity).toBe('error')
  })

  it('warns on unreachable nodes and missing end', () => {
    const f = sampleGraph()
    f.nodes.push({ id: 'n_x', type: 'end', name: 'Orphan', position: { x: 0, y: 200 }, final_label: null })
    const issue = validateGraph(f, { checks }).find((i) => i.code === 'unreachable')
    expect(issue).toMatchObject({ severity: 'warning', nodeId: 'n_x' })
    const noEnd = sampleGraph()
    noEnd.nodes = noEnd.nodes.filter((n) => n.type !== 'end')
    noEnd.edges = noEnd.edges.filter((e) => e.target !== 'n_end')
    const ne = validateGraph(noEnd, { checks }).find((i) => i.code === 'no-end')
    expect(ne?.severity).toBe('warning')
  })

  it('reachability follows cycles without looping forever', () => {
    expect(codes()).not.toContain('unreachable')
  })

  it('rejects empty and duplicate names (case-insensitive)', () => {
    const f = sampleGraph()
    f.nodes[1].name = '  '
    f.nodes[2].name = 'start'
    const c = codes(f)
    expect(c).toContain('empty-name')
    expect(c.filter((x) => x === 'duplicate-name')).toHaveLength(2)
  })

  it('requires agent and check fields', () => {
    const f = sampleGraph()
    const agent = f.nodes[1]
    if (agent.type === 'agent') agent.agent = null
    const check = f.nodes[3]
    if (check.type === 'check') check.check_id = null
    const c = codes(f)
    expect(c).toContain('agent-missing')
    expect(c).toContain('check-missing')
  })

  it('flags unknown and missing-file checks', () => {
    const f = sampleGraph()
    const check = f.nodes[3]
    if (check.type === 'check') check.check_id = 2
    expect(codes(f)).toContain('check-file-missing')
    if (check.type === 'check') check.check_id = 99
    expect(codes(f)).toContain('check-unknown')
    expect(validateGraph(f).map((i) => i.code)).not.toContain('check-unknown')
  })

  it('requires pass and fail on checks and done on agents/start', () => {
    const f = sampleGraph()
    f.edges = f.edges.filter((e) => e.id !== 'e_5' && e.id !== 'e_1')
    const missing = validateGraph(f, { checks }).filter((i) => i.code === 'missing-edge')
    expect(missing.map((i) => i.nodeId).sort()).toEqual(['n_start', 'n_tests'])
    expect(missing.find((i) => i.nodeId === 'n_tests')!.message).toContain('fail')
  })

  it('validates edge outcomes and duplicate edges, allowing parallel fan-out', () => {
    const f = sampleGraph()
    f.edges.push({ id: 'e_bad', source: 'n_plan', target: 'n_end', outcome: 'pass', label: null, max_retries: null })
    f.edges.push({ id: 'e_fan', source: 'n_plan', target: 'n_end', outcome: 'done', label: null, max_retries: null })
    f.edges.push({ id: 'e_dup', source: 'n_plan', target: 'n_end', outcome: 'done', label: null, max_retries: null })
    const c = validateGraph(f, { checks })
    expect(c.find((i) => i.code === 'bad-outcome')?.edgeId).toBe('e_bad')
    expect(c.filter((i) => i.code === 'duplicate-edge').map((i) => i.edgeId)).toEqual(['e_dup'])
  })

  it('join needs two or more branches and pass / fail edges', () => {
    const f = sampleGraph()
    f.nodes.push({ id: 'n_join', type: 'join', name: 'All reviews', position: { x: 0, y: 0 } })
    f.edges.push({ id: 'e_j1', source: 'n_plan', target: 'n_join', outcome: 'done', label: null, max_retries: null })
    let c = validateGraph(f, { checks }).filter((i) => i.nodeId === 'n_join')
    expect(c.map((i) => i.code).sort()).toEqual(['join-inputs', 'missing-edge', 'missing-edge'])
    f.edges.push(
      { id: 'e_j2', source: 'n_code', target: 'n_join', outcome: 'done', label: null, max_retries: null },
      { id: 'e_j3', source: 'n_join', target: 'n_end', outcome: 'pass', label: null, max_retries: null },
      { id: 'e_j4', source: 'n_join', target: 'n_code', outcome: 'fail', label: null, max_retries: 3 },
    )
    c = validateGraph(f, { checks }).filter((i) => i.nodeId === 'n_join')
    expect(c).toEqual([])
  })

  it('forbids outgoing edges from end and dangling edges', () => {
    const f = sampleGraph()
    f.edges.push({ id: 'e_end', source: 'n_end', target: 'n_code', outcome: 'done', label: null, max_retries: null })
    f.edges.push({ id: 'e_gone', source: 'n_code', target: 'n_nope', outcome: 'done', label: null, max_retries: null })
    const c = codes(f)
    expect(c).toContain('end-output')
    expect(c).toContain('dangling-edge')
  })

  it('empty graph reports no-start only as error', () => {
    const issues = validateGraph(emptyGraph())
    expect(countIssues(issues)).toEqual({ errors: 1, warnings: 0 })
  })

  it('counts and indexes issues', () => {
    const f = sampleGraph()
    f.edges = f.edges.filter((e) => e.id !== 'e_5')
    const issues = validateGraph(f, { checks })
    expect(countIssues(issues).errors).toBe(1)
    expect(issueIndex(issues).nodes.get('n_tests')).toHaveLength(1)
  })

  describe('feedback-target', () => {
    const withTarget = (feedback_target: string | null) => {
      const f = sampleGraph()
      const start = f.nodes.find((n) => n.type === 'start')!
      if (start.type === 'start') start.feedback_target = feedback_target
      return f
    }
    it('accepts null, agents and checks', () => {
      expect(codes(withTarget(null))).not.toContain('feedback-target')
      expect(codes(withTarget('n_code'))).not.toContain('feedback-target')
      expect(codes(withTarget('n_tests'))).not.toContain('feedback-target')
    })
    it('errors when the target is missing or not an agent/check', () => {
      const missing = validateGraph(withTarget('n_gone'), { checks }).filter((i) => i.code === 'feedback-target')
      expect(missing).toHaveLength(1)
      expect(missing[0]).toMatchObject({ severity: 'error', nodeId: 'n_start' })
      expect(codes(withTarget('n_end'))).toContain('feedback-target')
      expect(codes(withTarget('n_start'))).toContain('feedback-target')
    })
  })
})
