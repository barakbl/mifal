import { useId } from 'react'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useFeature } from '@/features/toggles/useFeature'
import type { WorkflowNode } from '@/lib/api/types'
import { useView } from '../lib/context'
import { AUTONOMOUS_TOGGLE, defaultPlace } from '../lib/autonomous'

const DEFAULT = '__default__'
type Place = 'ticket' | 'gate'

/**
 * "In autonomous umbrellas" (#1526): where a reviewer or a check runs in an autonomous umbrella (docs/autonomous-umbrella.md).
 * "At the gate" steps are skipped in the work tickets and run once at the end. Shown only while the toggle is on; the
 * caller shows it for reviewers and checks only.
 */
export function AutonomousField({ node, patch }: {
  node: Extract<WorkflowNode, { type: 'agent' | 'check' }>
  patch: (p: { in_autonomous: Place | null }) => void
}) {
  const on = useFeature(AUTONOMOUS_TOGGLE) === true
  const { readOnly } = useView()
  const id = useId()
  if (!on) return null
  const items = [
    { value: DEFAULT, label: defaultPlace(node) === 'gate' ? 'Default (at the gate)' : 'Default (in each ticket)' },
    { value: 'ticket', label: 'In each ticket' },
    { value: 'gate', label: 'At the gate' },
  ]
  return (
    <div className="grid gap-1.5">
      <label htmlFor={`${id}-in-autonomous`} className="text-xs font-medium text-muted-foreground">In autonomous umbrellas</label>
      <Select
        value={node.in_autonomous ?? DEFAULT}
        items={items}
        onValueChange={(v) => patch({ in_autonomous: v === DEFAULT ? null : (v as Place) })}
      >
        <SelectTrigger id={`${id}-in-autonomous`} data-testid="inspector-in-autonomous" className="h-10 w-full md:h-8" disabled={readOnly}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          {items.map((i) => (
            <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      <p className="text-xs text-muted-foreground">At the gate: skipped in the tickets, runs once at the end.</p>
    </div>
  )
}
