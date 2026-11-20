import type { WorkflowGraph } from '@/lib/api/types'
import { genEdgeId, newNode } from './ids'

/** What an editor opens with when a workflow has neither a draft nor a version: Start → End. */
export function starterGraph(): WorkflowGraph {
  const empty: WorkflowGraph = { schema_version: 1, nodes: [], edges: [] }
  const start = newNode('start', empty, { x: 0, y: 0 })
  const end = newNode('end', { ...empty, nodes: [start] }, { x: 400, y: 0 })
  return {
    schema_version: 1,
    nodes: [start, end],
    edges: [{ id: genEdgeId(), source: start.id, target: end.id, outcome: 'done', label: null, max_retries: null }],
  }
}
