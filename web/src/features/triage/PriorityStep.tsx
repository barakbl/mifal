import type { TriagePriority } from '@/lib/api/types'
import { Kbd } from '@/components/ui/kbd'
import { cn } from '@/lib/utils'
import { PRIORITIES } from './lib'

const HINT: Record<TriagePriority, string> = { low: 'When there is time', normal: 'The default', high: 'Before the rest' }

export function PriorityStep({ priority, onPick }: { priority: TriagePriority; onPick: (p: TriagePriority) => void }) {
  return (
    <div className="flex flex-col gap-3">
      <h2 className="text-base font-semibold">Priority</h2>
      <div role="radiogroup" aria-label="Priority" className="grid gap-2 sm:grid-cols-3">
        {PRIORITIES.map((p, i) => (
          <button
            key={p} type="button" role="radio" aria-checked={priority === p} data-testid="triage-priority-option" onClick={() => onPick(p)}
            className={cn(
              'flex min-h-14 flex-col items-start rounded-lg p-3 text-left ring-1 ring-inset outline-none focus-visible:ring-2 focus-visible:ring-ring',
              priority === p ? 'bg-accent ring-2 ring-foreground' : 'bg-card ring-border hover:bg-muted',
            )}
          >
            <span className="flex w-full items-center justify-between gap-2">
              <span className="text-sm font-medium capitalize">{p}</span>
              <Kbd data-testid="option-key" aria-hidden className="max-md:hidden">{i + 1}</Kbd>
            </span>
            <span className="text-xs text-muted-foreground">{HINT[p]}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
