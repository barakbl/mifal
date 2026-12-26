import { useQuery } from '@tanstack/react-query'
import { ArrowRightIcon, HistoryIcon, RefreshCwIcon, RocketIcon } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { TAB_BAR_PAD } from '@/components/mobile-tab-bar'
import { buttonVariants, Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { usePageTitle } from '@/hooks/use-page-title'
import { api, qk } from '@/lib/api/client'
import type { DeployCommit, DeployedCommit, DeployManagerView } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { DeployMerged } from './DeployMerged'
import { JobPanel, Pill, short } from './DeployShared'

/** The last deployed commit: history, shown for context. Not selectable. */
function LastDeployed({ last, count }: { last: DeployedCommit; count: number }) {
  return (
    <section data-testid="deploy-last" aria-label="Last deployed commit" className="space-y-1 rounded-xl border bg-muted/30 p-3 sm:px-4">
      <h2 className="flex items-center gap-2 text-xs font-medium text-muted-foreground"><HistoryIcon className="size-3.5" aria-hidden />Last deployed</h2>
      <p className="break-words text-sm font-medium">{last.subject || short(last.sha)}</p>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <code className="font-mono">{short(last.sha)}</code>
        {last.at ? <span>{formatRelative(last.at)}</span> : null}
        {last.release ? <span>release {last.release}</span> : null}
        {last.source === 'baseline' ? <Pill tone="muted" testId="deploy-baseline">Starting point</Pill> : null}
        {last.source === 'manual' ? <Pill tone="muted" testId="deploy-manual">Marked as deployed</Pill> : null}
        {count > 1 ? <span>{count - 1} earlier deployment{count > 2 ? 's' : ''} recorded</span> : null}
      </p>
    </section>
  )
}

function CommitList({ commits, selected, locked, onPick }: { commits: DeployCommit[]; selected: string | null; locked: boolean; onPick: (sha: string) => void }) {
  if (commits.length === 0) {
    return <p data-testid="deploy-empty" className="rounded-xl border p-4 text-sm text-muted-foreground">Nothing new to deploy: every commit on the default branch is already deployed.</p>
  }
  return (
    <div role="radiogroup" aria-label="Commits waiting to be deployed, newest first" className="divide-y overflow-hidden rounded-xl border">
      {commits.map((c) => {
        const on = c.sha === selected
        return (
          <label
            key={c.sha}
            data-testid={`deploy-commit-${short(c.sha)}`}
            className={cn('flex cursor-pointer items-start gap-3 p-3 sm:px-4', on && 'bg-muted/60', locked && !on && 'cursor-not-allowed opacity-60', 'max-md:min-h-11')}
          >
            <input type="radio" name="deploy-commit" className="mt-1 size-4 shrink-0" checked={on} disabled={locked} onChange={() => onPick(c.sha)} aria-label={`${short(c.sha)} ${c.subject}`} />
            <span className="min-w-0 flex-1 space-y-1">
              <span className="block break-words text-sm font-medium">{c.subject}</span>
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                <code className="font-mono">{short(c.sha)}</code>
                {c.ticket ? <span>#{c.ticket}</span> : null}
                {c.at ? <span>{formatRelative(c.at)}</span> : null}
                {c.verified ? <Pill tone="ok" testId="deploy-verified">Verified</Pill> : null}
              </span>
            </span>
          </label>
        )
      })}
    </div>
  )
}

export default function DeployPage() {
  const repo = useRepoId()
  usePageTitle(['Deploy', repo])
  const first = useRef(true)
  const q = useQuery<DeployManagerView>({
    queryKey: qk.deploy(repo),
    queryFn: () => {
      const refresh = first.current // the first read also fetches the default branch
      first.current = false
      return api.getDeploy(repo, refresh)
    },
    refetchInterval: (query) => (query.state.data?.locked || query.state.data?.job?.state === 'running' ? 2000 : false),
    refetchOnWindowFocus: false,
  })
  const view = q.data
  const running = view?.job?.state === 'running'
  const locked = !!view && (view.locked || running)
  const [picked, setPicked] = useState<string | null>(null)
  // locked to the running job's commit; else the user's pick; else the newest commit waiting
  const selected = (running ? view?.job?.sha : null) ?? picked ?? view?.commits[0]?.sha ?? null

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className={cn('mx-auto max-w-4xl space-y-5 px-4 py-8 sm:px-6 sm:py-10', TAB_BAR_PAD)}>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="flex min-w-0 flex-1 items-center gap-2 text-xl font-semibold"><RocketIcon className="size-5 shrink-0 text-muted-foreground" aria-hidden />Deploy</h1>
          <Button type="button" variant="outline" size="sm" data-testid="deploy-refresh" disabled={q.isFetching || locked} onClick={() => { first.current = true; void q.refetch() }}>
            <RefreshCwIcon className={cn('size-4', q.isFetching && 'motion-safe:animate-spin')} aria-hidden />Refresh
          </Button>
        </div>
        {q.isPending ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading commits" data-testid="deploy-skeleton">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14 w-full rounded-xl" />)}
          </div>
        ) : q.isError || !view ? (
          <p role="alert" data-testid="deploy-error" className="break-words text-sm text-status-fail-text">Couldn’t load the commits: {(q.error as Error | null)?.message ?? 'unknown error'}</p>
        ) : (
          <>
            <DeployMerged />
            {view.last_deployed ? <LastDeployed last={view.last_deployed} count={view.deployments.length} /> : null}
            <p className="text-sm text-muted-foreground">
              {view.commits.length ? <>{view.commits.length} commit{view.commits.length === 1 ? '' : 's'} on <code className="font-mono">{view.base}</code> {view.commits.length === 1 ? 'is' : 'are'} not deployed yet, newest first. Pick the one to ship: everything up to it goes out.</> : null}
              {view.more ? <span data-testid="deploy-more"> Only the newest {view.commits.length} are listed; older commits are pending too. Deploy one of these first.</span> : null}
              {view.in_prod_sha ? <> Prod is on <code className="font-mono">{short(view.in_prod_sha)}</code>.</> : null}
            </p>
            {view.deploys_paused ? <p role="alert" id="deploy-paused" data-testid="deploy-paused" className="text-sm text-status-warn-text">All deploys are paused (Global settings).</p> : null}
            {locked ? <p role="status" id="deploy-locked" data-testid="deploy-locked" className="text-sm text-muted-foreground">A {view.job?.kind ?? 'deploy'} is running: the screen is locked to it until it finishes.</p> : null}
            <CommitList commits={view.commits} selected={selected} locked={locked} onPick={setPicked} />
            {selected && view.commits.length ? (
              <div className="flex justify-end">
                <Link data-testid="deploy-continue" to={repoPath(repo, `/deploy/${selected}`)} className={buttonVariants()}>
                  Review {short(selected)}<ArrowRightIcon className="size-4" aria-hidden />
                </Link>
              </div>
            ) : null}
            {view.job ? <JobPanel repo={repo} job={view.job} sandboxes={view.sandboxes} /> : null}
          </>
        )}
      </main>
    </div>
  )
}
