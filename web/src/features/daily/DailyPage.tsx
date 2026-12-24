import { useState, type KeyboardEvent } from 'react'
import { Link, useParams } from 'react-router'
import { ChevronLeftIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import { HttpError } from '@/lib/api/client'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ActionItems } from './ActionItems'
import { DailyHistory } from './DailyHistory'
import { DailyTranscript } from './DailyTranscript'
import { endedLine } from './format'
import { useDaily, useRetrySummary } from './hooks'
import { StatusBadge } from './StatusBadge'
import { RecapSection } from './RecapSection'
import { SummaryPanel } from './SummaryPanel'

type Tab = 'transcript' | 'summary' | 'items' | 'past'
const TABS: { id: Tab; label: string; phoneOnly?: boolean }[] = [
  { id: 'transcript', label: 'Transcript', phoneOnly: true },
  { id: 'summary', label: 'Summary' },
  { id: 'items', label: 'Action items' },
  { id: 'past', label: 'Past dailies' },
]

/** `/r/:repo/dailies`: the history of the repo. `/r/:repo/dailies/:id`: one daily, read only. */
export default function DailyPage() {
  const { id } = useParams()
  const repo = useRepoId()
  const n = id == null ? null : Number(id)
  if (n == null) return <HistoryPage repo={repo} />
  if (!Number.isInteger(n) || n < 1) return <Missing repo={repo} />
  return <OneDaily key={n} repo={repo} id={n} />
}

function HistoryPage({ repo }: { repo: string }) {
  usePageTitle(['Dailies', repo])
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        <Button nativeButton={false} render={<Link to={repoPath(repo)} />} variant="ghost" size="sm" className="-ml-2 mb-2 max-md:h-11" data-testid="daily-history-back">
          <ChevronLeftIcon /> Back to {repo}
        </Button>
        <PageHeader title="Past dailies" description={`The saved stand-ups of ${repo}: transcript, summary and action items.`} />
        <DailyHistory repo={repo} />
      </main>
    </div>
  )
}

function Missing({ repo }: { repo: string }) {
  usePageTitle(['No such daily'])
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto flex max-w-3xl flex-col items-center px-4 py-20 text-center" data-testid="daily-missing">
        <h1 className="text-lg font-semibold">No such daily</h1>
        <p className="mt-1 text-sm text-muted-foreground">It may have been removed, or the link is wrong.</p>
        <Button nativeButton={false} render={<Link to={repoPath(repo, '/dailies')} />} variant="outline" className="mt-5 max-md:h-11">All past dailies</Button>
      </main>
    </div>
  )
}

function OneDaily({ repo, id }: { repo: string; id: number }) {
  const q = useDaily(repo, id)
  const retry = useRetrySummary(repo, id)
  const [tab, setTab] = useState<Tab>('summary')
  usePageTitle([`Daily #${id}`, repo])
  const onTabKey = (e: KeyboardEvent<HTMLElement>) => {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    // the phone-only tab is display:none on desktop, so only the visible tabs take part in the arrow keys
    const tabs = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>('[role=tab]')).filter((b) => getComputedStyle(b).display !== 'none')
    const at = tabs.indexOf(document.activeElement as HTMLButtonElement)
    if (at < 0) return
    e.preventDefault()
    const next = tabs[(at + step + tabs.length) % tabs.length]
    next.focus()
    setTab(next.id.replace('daily-tab-', '') as Tab)
  }
  if (q.isError && q.error instanceof HttpError && q.error.status === 404) return <Missing repo={repo} />
  const daily = q.data
  return (
    <div className="flex min-h-dvh flex-col lg:h-dvh">
      <SiteHeader />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2 sm:px-6">
        <Link to={repoPath(repo, '/dailies')} className="inline-flex items-center gap-1 text-sm text-primary hover:underline">
          <ChevronLeftIcon className="size-4" aria-hidden /> All past dailies
        </Link>
        <h1 className="text-base font-semibold">Daily</h1>
        {daily && <StatusBadge daily={daily} />}
      </div>
      {q.isPending ? (
        <div className="space-y-3 p-6" aria-busy="true" aria-label="Loading the daily" data-testid="daily-loading">
          <Skeleton className="h-8 w-1/2" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : !daily ? (
        <div className="mx-auto w-full max-w-xl p-6">
          <LoadError title="Could not load the daily" error={q.error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="daily-error" />
        </div>
      ) : daily.status === 'starting' || daily.status === 'running' ? (
        <main className="mx-auto flex w-full max-w-xl flex-col items-center px-6 py-20 text-center" data-testid="daily-in-progress">
          <h2 className="text-base font-semibold">This daily is in progress</h2>
          <p className="mt-1 text-sm text-muted-foreground">Its summary and action items appear here when it ends.</p>
          <Button nativeButton={false} render={<Link to={repoPath(repo, `/daily/${id}`)} />} className="mt-5 max-md:h-11">Open the live daily</Button>
          <Button nativeButton={false} render={<Link to={repoPath(repo)} />} variant="outline" className="mt-2 max-md:h-11">Back to {repo}</Button>
        </main>
      ) : (
        <div className="grid min-h-0 flex-1 lg:grid-cols-[minmax(0,1fr)_26rem]">
          <section className={cn('min-h-0 overflow-y-auto px-4 py-5 sm:px-6 max-lg:order-2', tab === 'transcript' ? 'block' : 'max-lg:hidden')}>
            <DailyTranscript entries={daily.entries} />
            <p className="mx-auto mt-6 w-fit rounded-full bg-muted px-3 py-1 text-xs text-muted-foreground" data-testid="daily-ended-line">{endedLine(daily)}</p>
            <p className="mt-4 border-t pt-3 text-center text-xs text-muted-foreground" data-testid="daily-readonly">A past daily is read-only.</p>
          </section>
          <aside className="flex min-h-0 flex-col border-t max-lg:contents lg:border-l lg:border-t-0" aria-label="Daily panel">
            {q.isError && (
              <p role="status" className="border-b bg-muted px-4 py-2 text-xs text-muted-foreground max-lg:order-1" data-testid="daily-refresh-error">Could not refresh. Showing what was loaded last.</p>
            )}
            {q.stalled && (
              <div role="status" className="flex flex-wrap items-center gap-2 border-b bg-muted px-4 py-2 text-xs text-muted-foreground max-lg:order-1" data-testid="daily-stalled">
                Still working. Refresh to check.
                <Button size="sm" variant="outline" className="max-md:h-11" onClick={q.refresh}>Refresh</Button>
              </div>
            )}
            <div role="tablist" aria-label="Daily sections" className="flex shrink-0 gap-1 overflow-x-auto border-b bg-background px-2 max-lg:sticky max-lg:top-[calc(3.5rem+var(--safe-top))] max-lg:z-20 max-lg:order-1" onKeyDown={onTabKey}>
              {TABS.map((t) => {
                const selected = tab === t.id || (tab === 'transcript' && t.id === 'summary')
                const active = tab === t.id
                return (
                  <button
                    key={t.id} type="button" role="tab" id={`daily-tab-${t.id}`} aria-selected={active} aria-controls="daily-tabpanel"
                    tabIndex={active ? 0 : -1} onClick={() => setTab(t.id)}
                    className={cn(
                      'h-11 shrink-0 border-b-2 px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
                      active ? 'border-primary font-medium' : selected ? 'border-transparent text-muted-foreground lg:border-primary lg:font-medium lg:text-foreground' : 'border-transparent text-muted-foreground',
                      t.phoneOnly && 'lg:hidden',
                    )}
                  >
                    {t.label}{t.id === 'items' && daily.item_list.length > 0 ? ` · ${daily.item_list.length}` : ''}
                  </button>
                )
              })}
            </div>
            <div
              id="daily-tabpanel" role="tabpanel" aria-labelledby={`daily-tab-${tab === 'transcript' ? 'summary' : tab}`}
              className={cn('min-h-0 flex-1 overflow-y-auto p-4 max-lg:order-1 max-lg:border-b', tab === 'transcript' && 'max-lg:hidden')}
            >
              {tab === 'past' ? (
                <>
                  <h2 className="mb-1 text-lg font-semibold">Past dailies · {repo}</h2>
                  <DailyHistory repo={repo} activeId={id} />
                </>
              ) : tab === 'items' ? (
                <>
                  <h2 className="mb-3 text-lg font-semibold">Action items · {daily.item_list.length}</h2>
                  <ActionItems repo={repo} dailyId={id} items={daily.item_list} status={daily.status} />
                </>
              ) : (
                <>
                  <RecapSection repo={repo} recap={daily.recap} />
                  <SummaryPanel
                    repo={repo} daily={daily} onRetry={() => retry.mutate()} retrying={retry.isPending}
                    retryError={retry.isError ? retry.error.message : null}
                    onReadTranscript={() => setTab('transcript')}
                  />
                  {(daily.status === 'done' || daily.status === 'interrupted') && daily.item_list.length > 0 && (
                    <div className="mt-6">
                      <h3 className="mb-2 text-sm font-semibold">Action items · {daily.item_list.length}</h3>
                      <ActionItems repo={repo} dailyId={id} items={daily.item_list} />
                    </div>
                  )}
                </>
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
  )
}
