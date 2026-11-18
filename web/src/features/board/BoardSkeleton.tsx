import { Skeleton } from '@/components/ui/skeleton'

const COLS = [3, 2, 2, 1, 2, 1, 2]

export function BoardSkeleton() {
  return (
    <div className="flex min-h-0 flex-1 gap-3 overflow-hidden" aria-busy="true" aria-label="Loading board" data-testid="board-skeleton">
      {COLS.map((n, i) => (
        <div key={i} className="flex w-72 shrink-0 flex-col gap-2 rounded-xl border bg-muted/40 p-2 max-md:w-full max-md:nth-[n+2]:hidden">
          <div className="flex items-center gap-2 px-1 py-1">
            <Skeleton className="size-4 rounded" />
            <Skeleton className="h-4 w-24" />
            <Skeleton className="ml-auto h-4 w-6 rounded-full" />
          </div>
          {Array.from({ length: n + 1 }, (_, k) => (
            <div key={k} className="flex flex-col gap-2 rounded-lg border bg-card p-3">
              <Skeleton className="h-3 w-10" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="mt-1 h-3 w-1/3" />
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}
