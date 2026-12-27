import type { WorkflowNode } from '@/lib/api/types'

/** The feature toggle that shows the setting (server/src/mifal/autonomous.py `TOGGLE`). */
export const AUTONOMOUS_TOGGLE = 'mifal-1522-autonomous-umbrella'

export type Place = 'ticket' | 'gate'

/**
 * The same defaults as server/src/mifal/runtime/autonomous_steps.py (#1526) — change both together.
 * Gate by default: the UI, UX and Docs reviewers (file prefixes of `_PANEL_FILES` in review_panel.py), the Spec review
 * (exactly `agent-spec.md`), and the `ci` and `contract` checks. Everything else runs in each ticket.
 */
const GATE_REVIEWER_PREFIXES = ['agent-ui', 'agent-ux', 'agent-docs']
const GATE_CHECKS = ['ci', 'contract']

const fileName = (agent: string | null) => (agent ?? '').split('/').pop() ?? ''

/** Whether the step has a place at all: only reviewers and checks do (a Coder or a Planner always runs in the ticket). */
export const hasPlace = (node: WorkflowNode, isReviewer: boolean) => node.type === 'check' || (node.type === 'agent' && isReviewer)

export function defaultPlace(node: WorkflowNode): Place {
  if (node.type === 'check') return node.check_kind && GATE_CHECKS.includes(node.check_kind) ? 'gate' : 'ticket'
  if (node.type === 'agent') {
    const name = fileName(node.agent)
    if (name === 'agent-spec.md' || GATE_REVIEWER_PREFIXES.some((p) => name.startsWith(p))) return 'gate'
  }
  return 'ticket'
}

/** Where `node` runs in an autonomous umbrella: its own setting, else the default of the step. */
export function placeOf(node: WorkflowNode, isReviewer: boolean): Place {
  if (!hasPlace(node, isReviewer)) return 'ticket'
  return (node.type === 'agent' || node.type === 'check' ? node.in_autonomous : null) ?? defaultPlace(node)
}
