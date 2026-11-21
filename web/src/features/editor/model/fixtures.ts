import type { WorkflowGraph } from '@/lib/api/types'

/** start -> plan -> code -> tests (pass -> end, fail -> code x3) */
export function sampleGraph(): WorkflowGraph {
  return {
    schema_version: 1,
    nodes: [
      { id: 'n_start', type: 'start', name: 'Start', position: { x: 0, y: 0 }, trigger_label: 'mifal:ready' },
      { id: 'n_plan', type: 'agent', name: 'Planner', position: { x: 320, y: 0 }, agent: 'agent-planner.md', model: null },
      { id: 'n_code', type: 'agent', name: 'Coder', position: { x: 640, y: 0 }, agent: 'agent-coder.md', model: 'opus' },
      { id: 'n_tests', type: 'check', name: 'Run tests', position: { x: 960, y: 0 }, check_id: 1 },
      { id: 'n_end', type: 'end', name: 'Done', position: { x: 1280, y: 0 }, final_label: 'mifal:done' },
    ],
    edges: [
      { id: 'e_1', source: 'n_start', target: 'n_plan', outcome: 'done', label: null, max_retries: null },
      { id: 'e_2', source: 'n_plan', target: 'n_code', outcome: 'done', label: null, max_retries: null },
      { id: 'e_3', source: 'n_code', target: 'n_tests', outcome: 'done', label: null, max_retries: null },
      { id: 'e_4', source: 'n_tests', target: 'n_end', outcome: 'pass', label: null, max_retries: null },
      { id: 'e_5', source: 'n_tests', target: 'n_code', outcome: 'fail', label: 'mifal:fixing', max_retries: 3 },
    ],
  }
}

export const emptyGraph = (): WorkflowGraph => ({
  schema_version: 1, nodes: [], edges: [],
})

/** agent files with roles, as the agents query returns them (role may be null = inferred) */
export const sampleAgents = [
  { file: 'agent-planner.md', role: 'planner' },
  { file: 'agent-coder.md', role: 'coder' },
  { file: 'agent-reviewer.md', role: 'reviewer' },
  { file: 'agent-researcher.md', role: 'researcher' },
  { file: 'agent-plain.md', role: null },
]

/** the phase 5 development template (docs/research-review.md §7), reduced to the new parts */
export function phase5Graph(): WorkflowGraph {
  const g = sampleGraph()
  g.nodes[1] = { ...g.nodes[1], agent: 'agent-planner.md' } as WorkflowGraph['nodes'][number]
  g.nodes[2] = { ...g.nodes[2], agent: 'agent-coder.md' } as WorkflowGraph['nodes'][number]
  g.nodes.push(
    { id: 'n_res', type: 'research', name: 'Research', position: { x: 320, y: 200 }, agent: null, model: 'claude-opus-5-5', effort: 'high', max_agents: 10, max_rounds: 2, allow_curl: false },
    { id: 'n_ask', type: 'review', name: 'Planner questions', position: { x: 320, y: 400 }, instructions: null },
    { id: 'n_verify', type: 'review', name: 'Verify task', position: { x: 640, y: 200 }, instructions: null },
  )
  g.edges.push(
    { id: 'e_r1', source: 'n_plan', target: 'n_res', outcome: 'research', label: null, max_retries: null },
    { id: 'e_r2', source: 'n_res', target: 'n_plan', outcome: 'done', label: null, max_retries: null },
    { id: 'e_a1', source: 'n_plan', target: 'n_ask', outcome: 'ask', label: null, max_retries: null },
    { id: 'e_a2', source: 'n_ask', target: 'n_plan', outcome: 'answered', label: null, max_retries: null },
    { id: 'e_v1', source: 'n_code', target: 'n_verify', outcome: 'no_changes', label: null, max_retries: null },
    { id: 'e_v2', source: 'n_verify', target: 'n_start', outcome: 'answered', label: null, max_retries: null },
  )
  return g
}
