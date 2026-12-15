// While the short job that proposes the directions runs: what it is doing, how long, what it may cost, and skeleton cards.
import { Loader2Icon } from 'lucide-react'
import { elapsedMs, formatCost, formatDuration, useNow } from '@/lib/format-run'
import { DIRECTIONS_CAP_USD } from './options'

export function ProposingDirections({ count, since }: { count: number; since: number }) {
  const now = useNow(true)
  return (
    <div data-testid="proposing-directions" className="space-y-3">
      <p role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground tabular-nums">
        <Loader2Icon className="size-4 animate-spin text-brand" aria-hidden />
        <span className="font-medium text-foreground">Proposing {count} {count === 1 ? 'direction' : 'directions'} from the brief</span>
        <span>{formatDuration(elapsedMs(new Date(since).toISOString(), null, now))}</span>
        <span>up to {formatCost(DIRECTIONS_CAP_USD)}</span>
      </p>
      <ul className="grid gap-3 md:grid-cols-2 lg:grid-cols-3" aria-hidden>
        {Array.from({ length: count }, (_, i) => (
          <li key={i} className="space-y-2 rounded-lg border p-3">
            <div className="h-3 w-16 animate-pulse rounded bg-muted" />
            <div className="h-9 animate-pulse rounded bg-muted/60" />
            <div className="h-20 animate-pulse rounded bg-muted/40" />
          </li>
        ))}
      </ul>
    </div>
  )
}
