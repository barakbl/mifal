// #1155: acceptance criteria of the split that restate a finding the design review decided to leave as is. Each one is
// dropped from its ticket, or its finding is reopened; Finish waits until none is left.
import { CircleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { Restated, SplitDraft } from '@/lib/api/types'

/** The body without the bullet `- <criterion>` (every copy of it). */
export function withoutCriterion(body: string, criterion: string): string {
  return body.split('\n').filter((ln) => ln.trim() !== `- ${criterion}`).join('\n')
}

/** The body without the decided line of a reopened finding. */
export function withoutDecided(body: string, line: string): string {
  return body.split('\n').filter((ln) => ln.trim() !== `- ${line}`).join('\n')
}

export const dropCriterion = (tickets: SplitDraft[], r: Restated): SplitDraft[] =>
  tickets.map((t) => (t.key === r.ticket ? { ...t, body: withoutCriterion(t.body, r.criterion) } : t))

export function RestatedCriteria({ items, busy, onDrop, onReopen }: {
  items: Restated[]; busy: boolean; onDrop: (r: Restated) => void; onReopen: (r: Restated) => void
}) {
  if (items.length === 0) return null
  return (
    <div role="alert" data-testid="split-restated" className="space-y-2 rounded-lg bg-status-fail/10 p-2.5 text-sm text-status-fail-text">
      <p className="flex items-start gap-2 font-medium">
        <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span>These criteria bring back a finding the design review already settled. Drop the criterion, or reopen the finding.</span>
      </p>
      <ul className="space-y-2">
        {items.map((r) => (
          <li key={`${r.ticket}|${r.pin_id}|${r.criterion}`} data-testid={`restated-${r.pin_id}`} className="space-y-1.5 rounded-md bg-background/60 p-2 text-foreground">
            <p className="break-words"><span className="font-medium">Ticket {r.ticket}:</span> {r.criterion}</p>
            <p className="break-words text-xs text-muted-foreground">Settled{r.screen ? ` on ${r.screen}` : ''}: {r.finding}</p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" className="max-md:h-11" disabled={busy} data-testid={`restated-drop-${r.pin_id}`} onClick={() => onDrop(r)}>Drop the criterion</Button>
              <Button size="sm" variant="outline" className="max-md:h-11" disabled={busy} data-testid={`restated-reopen-${r.pin_id}`} onClick={() => onReopen(r)}>Reopen the finding</Button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
