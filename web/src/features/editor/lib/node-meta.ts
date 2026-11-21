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
    stripe: 'bg-violet-500', tile: 'bg-violet-500/15 text-violet-600 dark:text-violet-400', text: 'text-violet-600 dark:text-violet-400',
    selected: 'border-violet-500 ring-violet-500/25', cssVar: 'oklch(0.58 0.2 295)',
  },
  review: {
    label: 'User review', icon: MessageSquareMore,
    description: 'Pauses the run until someone answers in mifal or on GitHub.',
    stripe: 'bg-teal-500', tile: 'bg-teal-500/15 text-teal-600 dark:text-teal-400', text: 'text-teal-600 dark:text-teal-400',
    selected: 'border-teal-500 ring-teal-500/25', cssVar: 'oklch(0.62 0.12 185)',
  },
}

export const NODE_TYPES: NodeType[] = ['start', 'agent', 'check', 'join', 'end', 'research', 'review']

export const OUTCOME_COLOR: Record<Outcome, string> = {
  pass: 'var(--node-start)',
  fail: 'var(--destructive)',
  done: 'var(--muted-foreground)',
  research: 'oklch(0.62 0.2 295)',
  ask: 'oklch(0.75 0.16 75)',
  no_changes: 'oklch(0.6 0.03 255)',
  answered: 'var(--node-start)',
}
