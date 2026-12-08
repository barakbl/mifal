import { Skeleton } from '@/components/ui/skeleton'
import { CHIP_SLOT, ROW_GRID } from './TriageRow'

/** The loaded list's shape (header, checkbox, two text lines, chip) so nothing shifts when the data arrives. */
export function TriageSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div data-testid="triage-loading" aria-busy="true" aria-label="Loading untriaged issues" role="status" className="overflow-hidden rounded-xl border bg-card">
      <div className="flex items-center gap-3 border-b px-3 py-2.5 sm:px-4">
        <Skeleton className="size-4 rounded-[4px]" />
        <Skeleton className="h-3.5 w-24" />
      </div>
      <ul className="divide-y">
        {Array.from({ length: rows }, (_, i) => (
          <li key={i} data-testid="triage-skeleton-row" className={ROW_GRID}>
            <Skeleton data-testid="skeleton-checkbox" className="size-4 rounded-[4px]" />
            <div className="min-w-0 space-y-1.5">
              <Skeleton className="h-4 w-4/5" />
              <Skeleton className="h-3 w-1/2" />
            </div>
            <div className={CHIP_SLOT}><Skeleton data-testid="skeleton-chip" className="h-6 w-28 rounded-full" /></div>
          </li>
        ))}
      </ul>
    </div>
  )
}
