import { CheckIcon, ShieldAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { PremortemRisk } from '@/lib/api/types'
import { cn } from '@/lib/utils'

const LIKELIHOOD: Record<PremortemRisk['likelihood'], string> = {
  low: 'bg-muted text-muted-foreground',
  medium: 'bg-status-warn/15 text-status-warn-text',
  high: 'bg-status-fail/10 text-status-fail-text',
}

/**
 * The risks of a Premortem turn as cards: one column on a phone, two from `md`. Each shows its likelihood, the sign it
 * would leave in the run, why it is likely here and the prevention. "Add to ticket" writes the Risks section into the
 * draft's context (the acceptance criteria stay as they are).
 */
export function PremortemCards({ risks, applied, onApply }: { risks: PremortemRisk[]; applied: boolean; onApply: () => void }) {
  return (
    <div className="w-full min-w-0" data-testid="premortem-risks">
      <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium tracking-wide text-muted-foreground uppercase">
        <ShieldAlertIcon className="size-3.5" aria-hidden /> Premortem: why this run could fail
      </p>
      <ul className="grid min-w-0 grid-cols-1 gap-2 md:grid-cols-2">
        {risks.map((r, i) => (
          <li key={i} className="min-w-0 rounded-xl border bg-card p-3 text-sm shadow-xs" data-testid="premortem-risk">
            <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
              <span className={cn('rounded-full px-2 py-0.5 text-xs font-medium', LIKELIHOOD[r.likelihood])} data-testid="premortem-likelihood">
                {r.likelihood}
              </span>
              <code className="rounded bg-muted px-1.5 py-0.5 text-xs break-all" data-testid="premortem-sign">{r.sign}</code>
            </div>
            <p className="font-medium break-words">{r.risk}</p>
            <p className="mt-1 break-words text-xs text-muted-foreground">{r.why_here}</p>
            <p className="mt-1.5 break-words text-xs">
              <span className="font-medium">Prevention:</span> {r.prevention}
            </p>
          </li>
        ))}
      </ul>
      <Button type="button" size="sm" variant={applied ? 'secondary' : 'default'} disabled={applied} onClick={onApply} data-testid="premortem-apply" className="mt-3 max-sm:h-10">
        {applied ? <CheckIcon /> : <ShieldAlertIcon />}
        {applied ? 'Added to ticket' : 'Add to ticket'}
      </Button>
    </div>
  )
}
