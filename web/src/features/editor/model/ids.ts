import { RESEARCH_DEFAULT_MODEL, type WorkflowGraph, type NodeType, type Position } from '@/lib/api/types'
import type { WorkflowNode } from './graph-types'

const ALPHABET = 'abcdefghijklmnopqrstuvwxyz0123456789'

function rand(len: number): string {
  let out = ''
  const cryptoObj = typeof crypto !== 'undefined' ? crypto : undefined
  if (cryptoObj?.getRandomValues) {
    const buf = new Uint8Array(len)
    cryptoObj.getRandomValues(buf)
    for (const b of buf) out += ALPHABET[b % ALPHABET.length]
  } else {
    for (let i = 0; i < len; i++) out += ALPHABET[Math.floor(Math.random() * ALPHABET.length)]
  }
  return out
}

function unique(prefix: string, taken: Set<string>): string {
  for (;;) {
    const id = `${prefix}_${rand(6)}`
    if (!taken.has(id)) return id
  }
}

export function genNodeId(taken: Iterable<string> = []): string {
  return unique('n', new Set(taken))
}

export function genEdgeId(taken: Iterable<string> = []): string {
  return unique('e', new Set(taken))
}

export const NODE_LABEL: Record<NodeType, string> = {
  start: 'Start',
  agent: 'Agent',
  check: 'Check',
  join: 'Join',
  end: 'End',
  research: 'Research',
  review: 'User review',
  studio: 'Design studio',
  net: 'Safety net',
  prod_verify: 'Prod verify',
}

/** "Agent" -> "Agent", then "Agent 2", "Agent 3"... against existing names (case-insensitive). */
export function suggestName(base: string, existing: Iterable<string>): string {
  const taken = new Set([...existing].map((n) => n.trim().toLowerCase()))
  if (!taken.has(base.toLowerCase())) return base
  for (let i = 2; ; i++) {
    const candidate = `${base} ${i}`
    if (!taken.has(candidate.toLowerCase())) return candidate
  }
}

/** Name for a copy of `name`: "Planner" -> "Planner 2" (strips an existing numeric suffix first). */
export function copyName(name: string, existing: Iterable<string>): string {
  const base = name.replace(/\s+\d+$/, '').trim() || name
  return suggestName(base, existing)
}

export function newNode(type: NodeType, graph: WorkflowGraph, position: Position, id?: string): WorkflowNode {
  const nodeId = id ?? genNodeId(graph.nodes.map((n) => n.id))
  const name = suggestName(NODE_LABEL[type], graph.nodes.map((n) => n.name))
  switch (type) {
    case 'start':
      return { id: nodeId, type, name, position, trigger_label: 'mifal:ready' }
    case 'agent':
      return { id: nodeId, type, name, position, agent: null, model: null }
    case 'check':
      return { id: nodeId, type, name, position, check_id: null }
    case 'join':
      return { id: nodeId, type, name, position }
    case 'end':
      return { id: nodeId, type, name, position, final_label: 'mifal:done' }
    case 'research':
      return {
        id: nodeId, type, name, position, agent: null, model: RESEARCH_DEFAULT_MODEL, effort: 'high',
        max_agents: 10, max_rounds: 2, allow_curl: false,
      }
    case 'review':
      return { id: nodeId, type, name, position, instructions: null }
    case 'net':
    case 'studio':
      return { id: nodeId, type, name, position, instructions: null }
    case 'prod_verify':
      return { id: nodeId, type, name, position, suites: [], wait_s: 0, on_failure: null }
  }
}
