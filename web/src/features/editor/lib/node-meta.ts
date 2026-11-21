import { Bot, Flag, FlaskConical, Merge, MessageSquareMore, Play, ShieldCheck, type LucideIcon } from 'lucide-react'
import type { NodeType, Outcome } from '@/lib/api/types'

export interface NodeMeta {
  label: string
  icon: LucideIcon
  description: string
  /** static class strings so Tailwind can see them */
  stripe: string
  tile: string
  text: string
  selected: string
  cssVar: string
}

export const NODE_META: Record<NodeType, NodeMeta> = {
  start: {
    label: 'Start', icon: Play,
    description: 'Where an issue enters the graph. One per graph.',
    stripe: 'bg-node-start', tile: 'bg-node-start/15 text-node-start', text: 'text-node-start',
    selected: 'border-node-start ring-node-start/25', cssVar: 'var(--node-start)',
  },
  agent: {
    label: 'Agent', icon: Bot,
    description: 'Hands the issue to an AI agent.',
    stripe: 'bg-node-agent', tile: 'bg-node-agent/15 text-node-agent', text: 'text-node-agent',
    selected: 'border-node-agent ring-node-agent/25', cssVar: 'var(--node-agent)',
  },
  check: {
    label: 'Check', icon: ShieldCheck,
    description: 'Runs a script and branches on pass or fail.',
    stripe: 'bg-node-check', tile: 'bg-node-check/15 text-node-check', text: 'text-node-check',
    selected: 'border-node-check ring-node-check/25', cssVar: 'var(--node-check)',
  },
  join: {
    label: 'Join', icon: Merge,
    description: 'Waits for parallel branches, then passes or fails.',
    stripe: 'bg-node-join', tile: 'bg-node-join/15 text-node-join', text: 'text-node-join',
    selected: 'border-node-join ring-node-join/25', cssVar: 'var(--node-join)',
  },
  end: {
    label: 'End', icon: Flag,
    description: 'Finishes the run and applies a final label.',
    stripe: 'bg-node-end', tile: 'bg-node-end/15 text-node-end', text: 'text-node-end',
    selected: 'border-node-end ring-node-end/25', cssVar: 'var(--node-end)',
  },
  research: {
    label: 'Research', icon: FlaskConical,
    description: 'Swarm of researchers that answer the Planner’s questions in parallel.',
    stripe: 'bg-node-research', tile: 'bg-node-research/15 text-node-research', text: 'text-node-research',
    selected: 'border-node-research ring-node-research/25', cssVar: 'var(--node-research)',
  },
  review: {
    label: 'User review', icon: MessageSquareMore,
    description: 'Pauses the run until someone answers in mifal or on GitHub.',
    stripe: 'bg-node-review', tile: 'bg-node-review/15 text-node-review', text: 'text-node-review',
    selected: 'border-node-review ring-node-review/25', cssVar: 'var(--node-review)',
  },
}

export const NODE_TYPES: NodeType[] = ['start', 'agent', 'check', 'join', 'end', 'research', 'review']

export const OUTCOME_COLOR: Record<Outcome, string> = {
  pass: 'var(--node-start)',
  fail: 'var(--destructive)',
  done: 'var(--muted-foreground)',
  research: 'var(--node-research)',
  ask: 'var(--node-review)',
  no_changes: 'var(--status-warn)',
  answered: 'var(--node-start)',
}
