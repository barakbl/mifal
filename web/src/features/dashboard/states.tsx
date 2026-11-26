import { ChartNoAxesGanttIcon, RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'

export function TimelineSkeleton() {
  return (
    <div data-testid="timeline-skeleton" aria-busy="true" aria-label="Loading timeline" className="overflow-hidden rounded-xl border bg-card">
      <div className="flex items-center justify-between border-b px-3 py-2.5"><Skeleton className="h-4 w-24" /><Skeleton className="h-6 w-20" /></div>
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <div key={i} className="flex items-center gap-3 border-b px-3 last:border-b-0" style={{ height: 44 }}>
          <div className="flex w-40 flex-col gap-1.5"><Skeleton className="h-3 w-32" /><Skeleton className="h-3 w-20" /></div>
          <Skeleton className="h-5 rounded-md" style={{ width: `${20 + ((i * 17) % 45)}%`, marginLeft: `${(i * 13) % 30}%` }} />
        </div>
      ))}
    </div>
  )
}

export function EmptyWindow({ filtered, onWiden, onClear, canWiden }: { filtered: boolean; onWiden: () => void; onClear: () => void; canWiden: boolean }) {
  return (
    <Empty data-testid="dashboard-empty" className="rounded-xl border bg-card py-16">
      <EmptyHeader>
        <EmptyMedia variant="icon"><ChartNoAxesGanttIcon /></EmptyMedia>
        <EmptyTitle>No runs in this window</EmptyTitle>
        <EmptyDescription>{filtered ? 'Nothing matches these filters here. Widen the window or relax the filters.' : 'Runs show up here as soon as a ticket is worked on.'}</EmptyDescription>
      </EmptyHeader>
      <EmptyContent className="flex-row justify-center gap-2">
        {canWiden && <Button onClick={onWiden}>Widen to 30 days</Button>}
        {filtered && <Button variant="outline" onClick={onClear}>Clear filters</Button>}
      </EmptyContent>
    </Empty>
  )
}

export function ErrorState({ message, onRetry, retrying }: { message: string; onRetry: () => void; retrying: boolean }) {
  return (
    <div role="alert" data-testid="dashboard-error" className="flex flex-col items-center rounded-xl border bg-card px-6 py-14 text-center">
      <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive"><TriangleAlertIcon className="size-5" /></div>
      <h2 className="text-base font-semibold">Couldn’t load the dashboard</h2>
      <p className="mt-1 max-w-sm text-sm text-muted-foreground">{message || 'The server did not respond.'}</p>
      <Button variant="outline" className="mt-5 max-md:h-11" onClick={onRetry} disabled={retrying}>
        <RotateCwIcon className={retrying ? 'animate-spin' : ''} /> Retry
      </Button>
    </div>
  )
}
