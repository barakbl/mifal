import type { Factory } from '@/lib/api/types'

/** start -> plan -> code -> tests (pass -> end, fail -> code x3) */
export function sampleFactory(): Factory {
  return {
    schema_version: 1,
    name: 'sample',
    description: 'sample factory',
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

export const emptyFactory = (): Factory => ({
  schema_version: 1, name: 'empty', description: '', nodes: [], edges: [],
})
