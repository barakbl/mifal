import { useSearchParams } from 'react-router'
import { RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { usePageTitle } from '@/hooks/use-page-title'
import { useNow } from '@/lib/format-run'
import { useTriage } from './hooks'
import { RecentList } from './RecentList'
import { TriageShell } from './TriageShell'
import { UNDO_MINUTES } from './lib'

/** Recently triaged: the last 24 hours, undo while the window is open. */
export default function RecentPage() {
  usePageTitle(['Recently triaged'])
  const repo = useSearchParams()[0].get('repo') || null
  const q = useTriage(repo ? { repo } : {})
  const now = useNow(true, 15_000)
  return (
    <TriageShell
      title="Recently triaged"
      subtitle={`Your last triage decisions. Undo puts the issue back in the triage queue (available for ${UNDO_MINUTES} minutes).`}
    >
      {q.isPending ? (
        <div data-testid="recent-loading" role="status" aria-label="Loading recently triaged" className="flex flex-col gap-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-36 rounded-xl" />)}</div>
      ) : q.isError && !q.data ? (
        <div role="alert" data-testid="recent-error" className="flex flex-col items-center rounded-2xl border bg-card px-6 py-14 text-center">
          <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive"><TriangleAlertIcon className="size-5" aria-hidden /></div>
          <h2 className="text-base font-semibold">Couldn’t load recently triaged</h2>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground">{q.error.message || 'The server did not respond.'}</p>
          <Button variant="outline" className="mt-5 max-md:h-11" onClick={() => void q.refetch()} disabled={q.isFetching}>
            <RotateCwIcon className={q.isFetching ? 'animate-spin' : ''} aria-hidden /> Retry
          </Button>
        </div>
      ) : (
        <RecentList items={q.data?.recent ?? []} now={now} fetchedAt={q.dataUpdatedAt} listTo={repo ? `/triage?repo=${encodeURIComponent(repo)}` : '/triage'} />
      )}
    </TriageShell>
  )
}
