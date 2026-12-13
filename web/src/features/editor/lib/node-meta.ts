import { Bot, Flag, FlaskConical, GitPullRequestArrow, LifeBuoy, Merge, MessageSquareMore, Palette, Play, Rocket, SearchCheck, ShieldCheck, Wrench, type LucideIcon } from 'lucide-react'
import type { CheckKind, NodeType, Outcome, StepNodeType } from '@/lib/api/types'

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
  studio: {
    label: 'Design studio', icon: Palette,
    description: 'Parks the run in the design studio until the design is finished or closed.',
    stripe: 'bg-node-review', tile: 'bg-node-review/15 text-node-review', text: 'text-node-review',
    selected: 'border-node-review ring-node-review/25', cssVar: 'var(--node-review)',
  },
  net: {
    label: 'Safety net', icon: LifeBuoy,
    description: 'Waits here while the safety net is built.',
    stripe: 'bg-node-review', tile: 'bg-node-review/15 text-node-review', text: 'text-node-review',
    selected: 'border-node-review ring-node-review/25', cssVar: 'var(--node-review)',
  },
  prod_verify: {
    label: 'Prod verify', icon: Rocket,
    description: 'After the merge: deploys the merged commit and smoke-tests prod, then the task is Done.',
    stripe: 'bg-node-prod', tile: 'bg-node-prod/15 text-node-prod', text: 'text-node-prod',
    selected: 'border-node-prod ring-node-prod/25', cssVar: 'var(--node-prod)',
  },
}

/** Run steps include the synthetic Repair step, which has no editor node. */
export const STEP_META: Record<StepNodeType, NodeMeta> = {
  ...NODE_META,
  repair: {
    label: 'Repair', icon: Wrench,
    description: 'Diagnoses a failing check or setup and fixes the command.',
    stripe: 'bg-status-warn', tile: 'bg-status-warn/15 text-status-warn-text', text: 'text-status-warn-text',
    selected: 'border-status-warn ring-status-warn/25', cssVar: 'var(--status-warn)',
  },
  findings_check: {
    label: 'Check findings', icon: SearchCheck,
    description: 'Checks each blocking finding against the code before a fix round.',
    stripe: 'bg-status-warn', tile: 'bg-status-warn/15 text-status-warn-text', text: 'text-status-warn-text',
    selected: 'border-status-warn ring-status-warn/25', cssVar: 'var(--status-warn)',
  },
}

/** The GitHub CI entry (a check node of kind `ci`): one label and description for the palette, add sheet and context menu. */
export const CI_META = {
  label: 'GitHub CI',
  icon: GitPullRequestArrow,
  description: 'Pushes the branch, waits for the GitHub checks, and sends a red run back to the Coder.',
}

export const CHECK_KIND_LABEL: Record<CheckKind, string> = { test: 'Test', lint: 'Lint', typecheck: 'Typecheck', build: 'Build', ci: 'GitHub CI', contract: 'Contract tests', net: 'Safety net check', net_first: 'Net first' }

/** Canvas subtitle of a check node that follows the repo profile: "Test · profile". */
export const checkKindSubtitle = (kind: CheckKind): string => (kind === 'ci' ? 'Waits for the GitHub checks' : kind === 'contract' ? 'Checks the API contract' : kind === 'net' ? 'Runs the safety net scenarios' : kind === 'net_first' ? 'Area net before a refactor' : `${CHECK_KIND_LABEL[kind]} · profile`)

/** What a palette drag carries for the GitHub CI entry: a check node of kind `ci` (#393) */
export const PALETTE_CI = 'github-ci'

export const NODE_TYPES: NodeType[] = ['start', 'agent', 'check', 'join', 'end', 'research', 'review', 'prod_verify']

/** Node types a workflow holds once: adding a second one is refused (the palette entry is disabled). */
export const SINGLE_NODE_TYPES: NodeType[] = ['start', 'prod_verify']
/** The "After merge" section of the editor: nodes that sit outside the flow and have no connections. */
export const AFTER_MERGE_TYPES: NodeType[] = ['prod_verify']

export const OUTCOME_COLOR: Record<Outcome, string> = {
  pass: 'var(--node-start)',
  fail: 'var(--destructive)',
  done: 'var(--muted-foreground)',
  research: 'var(--node-research)',
  ask: 'var(--node-review)',
  no_changes: 'var(--status-warn)',
  answered: 'var(--node-start)',
  deep: 'var(--node-agent)',
}
