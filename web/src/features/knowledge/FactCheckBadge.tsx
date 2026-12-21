import { CheckIcon, CircleAlertIcon, LoaderCircleIcon, XIcon } from 'lucide-react'
import type { FactCheck } from '@/lib/api/types'
import { cn } from '@/lib/utils'

export type FactState = 'holds' | 'flipped' | 'error' | 'running'

/** What a check last said: no result yet = running; a check that could not run (error, timeout) is "error". */
export function factState(c: FactCheck): FactState {
  return c.last_result === 'holds' ? 'holds' : c.last_result === 'flipped' ? 'flipped' : c.last_result == null ? 'running' : 'error'
}

/** The newest fact check of each note, by the note's id. */
export function latestByNote(checks: FactCheck[]): Map<string, FactCheck> {
  const out = new Map<string, FactCheck>()
  for (const c of checks) {
    if (c.subject_kind !== 'note') continue
    const seen = out.get(c.subject)
    if (!seen || c.id > seen.id) out.set(c.subject, c)
  }
  return out
}

const LOOK: Record<FactState, { label: string; cls: string; Icon: typeof CheckIcon }> = {
  holds: { label: 'holds', cls: 'border-status-ok/40 bg-status-ok/10 text-status-ok-text', Icon: CheckIcon },
  flipped: { label: 'flipped', cls: 'border-status-fail/40 bg-status-fail/10 text-status-fail-text', Icon: XIcon },
  error: { label: 'error', cls: 'border-status-warn/40 bg-status-warn/10 text-status-warn-text', Icon: CircleAlertIcon },
  running: { label: 'running', cls: 'border-dashed text-muted-foreground', Icon: LoaderCircleIcon },
}

/** "Fact check · holds" on a note row, or the plain "No fact check" (the claim is advice, not a fact a script can test). */
export function FactCheckBadge({ check }: { check: FactCheck | undefined }) {
  if (!check) return <span data-testid="fact-none" className="text-xs text-muted-foreground">No fact check</span>
  const state = factState(check)
  const { label, cls, Icon } = LOOK[state]
  return (
    <span data-testid="fact-badge" data-state={state} className={cn('inline-flex w-fit items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium', cls)}>
      <Icon aria-hidden className={cn('size-3', state === 'running' && 'motion-safe:animate-spin')} />Fact check · {label}
    </span>
  )
}
