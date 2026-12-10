// The autonomy dial (docs/autonomy.md, #622): how readily the Planner stops to ask the owner.
import type { Autonomy } from '@/lib/api/types'

export const AUTONOMY_LEVELS: { level: Autonomy; label: string; short: string; help: string }[] = [
  { level: 3, label: 'Decide for me', short: '3', help: 'The Planner decides. A high-risk decision holds the merge until you approve it.' },
  { level: 2, label: 'Ask when it matters', short: '2', help: 'The Planner asks only when the answer changes the plan.' },
  { level: 1, label: 'Ask me everything', short: '1', help: 'The Planner asks about every open choice.' },
]

export const autonomyLabel = (level: Autonomy): string => AUTONOMY_LEVELS.find((l) => l.level === level)?.label ?? String(level)

/** Said wherever a level changes: the Planner reads it at the start of its step, not in the middle of one. */
export const APPLIES_NEXT = 'Applies from the next planning step.'

/** The merge detail the server writes while a merge waits for the owner (autonomy.hold_detail). */
export const HOLD_PREFIX = 'Waiting for your approval'

export const DEFAULT_AUTONOMY: Autonomy = 3
