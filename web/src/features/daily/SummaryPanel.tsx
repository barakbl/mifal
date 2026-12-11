import { ChevronLeftIcon, Loader2Icon, RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { DailyView } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { formatDuration, formatWhen, plural } from './format'

/** "Thu 11 Dec · 09:30 · 14 min · 5 agents" */
export function metaLine(d: DailyView): string {
  return [formatWhen(d.started_at), d.duration_s != null ? formatDuration(d.duration_s) : null, plural(d.participants, 'agent')].filter(Boolean).join(' · ')
}

/** The Summary tab: generating, failed (retry) or done. */
export function SummaryPanel({ repo, daily, onRetry, retrying, retryError, onReadTranscript }: {
  repo: string
  daily: DailyView
  onRetry: () => void
  retrying: boolean
  retryError: string | null
  onReadTranscript: () => void
}) {
  return (
    <div data-testid="daily-summary-panel">
      <Link to={repoPath(repo)} className="mb-3 inline-flex items-center gap-1 text-sm text-primary hover:underline max-md:min-h-11 max-md:items-center">
        <ChevronLeftIcon className="size-4" aria-hidden /> Back to {repo}
      </Link>
      <p className="text-xs text-muted-foreground">{metaLine(daily)}</p>
      <h2 className="mb-3 mt-2 text-lg font-semibold">Summary</h2>
      {daily.status === 'summarizing' ? (
        <div aria-busy="true" role="status" data-testid="daily-summary-generating">
          <p className="mb-3 flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2Icon className="size-4 animate-spin" aria-hidden /> Writing the summary…
          </p>
          <Skeleton className="mb-2 h-4 w-full" />
          <Skeleton className="mb-2 h-4 w-5/6" />
          <Skeleton className="h-4 w-2/3" />
          <p className="mt-3 text-xs text-muted-foreground">The transcript is already saved. This usually takes under a minute.</p>
        </div>
      ) : daily.status === 'summary_failed' ? (
        <div role="alert" className="rounded-xl border border-destructive/40 bg-destructive/5 p-4" data-testid="daily-summary-failed">
          <p className="flex items-center gap-2 text-sm font-semibold text-destructive">
            <TriangleAlertIcon className="size-4" aria-hidden /> The summary could not be written
          </p>
          {daily.error && <p className="mt-1 break-words text-sm text-muted-foreground">{daily.error}</p>}
          {retryError && <p className="mt-1 break-words text-sm text-destructive" data-testid="daily-retry-error">{retryError}</p>}
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" className="max-md:h-11" onClick={onRetry} disabled={retrying}>
              <RotateCwIcon className={retrying ? 'animate-spin' : ''} /> Try again
            </Button>
            <Button size="sm" variant="outline" className="max-md:h-11 lg:hidden" onClick={onReadTranscript}>Read the transcript</Button>
          </div>
        </div>
      ) : (
        <p className="whitespace-pre-wrap break-words text-sm leading-relaxed" data-testid="daily-summary-text">
          {daily.summary || 'This daily has no summary.'}
        </p>
      )}
    </div>
  )
}
