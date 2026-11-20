// Editor-facing names for the graph model (docs/workflows.md §1). The shared contract in lib/api/types.ts still
// spells the node/edge types `FactoryNode`/`FactoryEdge`; this is the one place that bridges the names.
import type { FactoryEdge, FactoryNode } from '@/lib/api/types'

export type WorkflowNode = FactoryNode
export type WorkflowEdge = FactoryEdge
export type { WorkflowGraph } from '@/lib/api/types'
