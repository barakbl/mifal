import { Loader2Icon } from 'lucide-react'
import type { StudioJob } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'

/** A running build / apply job: what it is, its cap and a spinner. The page polls until it ends. */
export function Working({ job, what }: { job: StudioJob; what: string }) {
  return (
    <div role="status" data-testid="design-working" className="flex items-center gap-2.5 rounded-xl border bg-card p-3 text-sm">
      <Loader2Icon className="size-4 shrink-0 animate-spin text-brand" aria-hidden />
      <span className="min-w-0 flex-1">{what} <span className="break-words text-muted-foreground">(job {job.id}, up to {formatCost(job.cap_usd)}; {formatCost(job.cost_usd)} so far)</span></span>
    </div>
  )
}
