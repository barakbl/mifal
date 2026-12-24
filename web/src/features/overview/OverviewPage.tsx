import { Hint } from '@/components/hint'
import { useState } from 'react'
import { FolderGit2Icon, PlusIcon, RotateCwIcon, TriangleAlertIcon, WorkflowIcon } from 'lucide-react'
import { Link } from 'react-router'
import { StatusDot } from '@/components/run-status'
import { pillModel } from '@/components/runtime-pill'
import { RepoStatusDot } from '@/components/repo-status'
import { SiteHeader } from '@/components/site-header'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { describeKinds } from '@/features/attention/kinds'
import { InboxSection } from '@/features/inbox/InboxSection'
import { useAttention } from '@/features/inbox/useAttention'
import { useAddRepoDialog } from '@/features/repos/AddRepoDialog'
import { WorkflowCountChips } from '@/features/workflows/WorkflowCountChips'
import { GithubMark } from '@/features/repos/GithubMark'
import { runLabel, tildify } from '@/features/repos/lib'
import { useRelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import { RemoveRepoDialog } from '@/features/repos/RemoveRepoDialog'
import type { RepoSummary, RunSummary } from '@/lib/api/types'
import { elapsedMs, formatDuration, useNow } from '@/lib/format-run'
import { repoPath, useRepos } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { usePageTitle } from '@/hooks/use-page-title'

function EnginePill({ repo }: { repo: RepoSummary }) {
  if (!repo.runtime) {
    return (
      <span data-testid="engine-pill" data-kind="off" className="inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full bg-muted px-2.5 text-xs font-medium text-muted-foreground ring-1 ring-border ring-inset">
        <span aria-hidden className="size-1.5 rounded-full bg-muted-foreground/50" /> Engine off
      </span>
    )
  }
  const m = pillModel(repo.runtime)
  const label = m.kind === 'external' ? 'Observer' : m.short
  return (
    <Hint text={m.label}><span data-testid="engine-pill" data-kind={m.kind} className={cn('inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium ring-1 ring-inset', m.tone)}>
      <span aria-hidden className={cn('size-1.5 rounded-full', m.dot, m.kind === 'running' && 'motion-safe:animate-pulse')} />
      {label}
    </span></Hint>
  )
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: 'active' | 'fail' | 'ok' }) {
  const on = value > 0
  const toneCls = !on ? 'text-muted-foreground' : tone === 'fail' ? 'text-status-fail-text' : tone === 'active' ? 'text-status-active-text' : tone === 'ok' ? 'text-status-ok-text' : 'text-foreground'
  return (
    <div data-testid={`stat-${label.toLowerCase().replace(' ', '-')}`} className={cn('flex min-w-0 flex-col rounded-lg px-2.5 py-1.5 ring-1 ring-inset', on ? 'bg-muted/60 ring-border' : 'ring-border/60')}>
      <span className={cn('text-base leading-tight font-semibold tabular-nums', toneCls)}>{value}</span>
      <span className="truncate text-[11px] text-muted-foreground">{label}</span>
    </div>
  )
}

function LiveRun({ repo, run, now }: { repo: RepoSummary; run: RunSummary; now: number }) {
  const running = run.status === 'running'
  const ms = running ? elapsedMs(run.started_at ?? run.created_at, null, now) : null
  const title = run.issue?.title ?? (run.kind === 'explore' ? 'Exploring the repo' : run.kind === 'feedback' ? 'Review feedback' : run.kind === 'review' ? 'Review rerun' : 'Run')
  return (
    <li>
      <Link
        to={repoPath(repo.id, `/runs/${encodeURIComponent(run.ticket)}/${run.seq}`)}
        data-testid="live-run"
        className="relative z-10 -mx-1.5 flex min-h-9 items-center gap-2 rounded-md px-1.5 py-1 text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <StatusDot status={run.status} />
        <span className="shrink-0 font-mono text-xs text-muted-foreground">{runLabel(run)}</span>
        <span className="min-w-0 flex-1 truncate">{title}</span>
        {run.current[0] && <span className="hidden max-w-[7rem] shrink-0 truncate text-xs text-muted-foreground sm:inline">{run.current[0]}</span>}
        <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{running ? formatDuration(ms) : 'queued'}</span>
      </Link>
    </li>
  )
}

function RepoCard({ repo, now, onRemove }: { repo: RepoSummary; now: number; onRemove: (r: RepoSummary) => void }) {
  const missing = repo.state !== 'ok'
  const relocate = useRelocateRepoDialog((s) => s.open)
  const attention = useAttention().data?.items.filter((i) => i.repo === repo.id) ?? []
  const brain = repo.knowledge_pending ?? 0
  return (
    <article
      data-testid="repo-card"
      data-repo={repo.id}
      data-state={repo.state}
      aria-label={repo.name}
      className={cn(
        'relative flex flex-col gap-3 rounded-2xl border bg-card p-4 shadow-[var(--shadow-card)] transition-colors sm:p-5',
        missing ? 'border-dashed bg-muted/30' : 'hover:border-foreground/25 has-[a.stretch:focus-visible]:ring-3 has-[a.stretch:focus-visible]:ring-ring/50',
      )}
    >
      <div className={cn('flex items-start gap-3', missing && 'opacity-60')}>
        <span className="relative grid size-9 shrink-0 place-items-center rounded-lg bg-muted text-muted-foreground">
          <FolderGit2Icon className="size-[18px]" aria-hidden />
          <RepoStatusDot repo={repo} className="absolute -top-0.5 -right-0.5 ring-2 ring-card rounded-full" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-base leading-tight font-semibold tracking-tight">
            {missing ? repo.name : (
              <Link to={repoPath(repo.id)} className="stretch rounded-sm outline-none after:absolute after:inset-0 after:rounded-2xl">{repo.name}</Link>
            )}
          </h2>
          <div className="mt-1 flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
            {repo.github ? (
              <><GithubMark className="size-3.5" /><span className="truncate font-mono" data-testid="repo-github">{repo.github}</span></>
            ) : (
              <>
                <span>No GitHub remote</span>
                {!missing && (
                  <Link to={repoPath(repo.id, '/settings')} className="relative z-10 rounded-sm font-medium text-foreground underline underline-offset-2 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:py-2 touch-target-inline" data-testid="connect-github">Connect</Link>
                )}
              </>
            )}
          </div>
        </div>
        {missing ? (
          <Badge variant="destructive" data-testid="missing-badge" className="h-6 px-2.5">{repo.state === 'not_git' ? 'Not a git repo' : 'Missing'}</Badge>
        ) : (
          <EnginePill repo={repo} />
        )}
      </div>

      <p className={cn("block min-w-0 font-mono text-xs text-muted-foreground", missing && "opacity-60")} data-testid="repo-path"><Hint text={repo.path} className="block truncate">{tildify(repo.path)}</Hint></p>

      {missing ? (
        <div className="mt-auto flex flex-col gap-2 pt-1">
          {repo.state_detail && <p className="text-xs text-muted-foreground">{repo.state_detail}</p>}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" className="max-md:h-11" data-testid="relocate-btn" onClick={() => relocate(repo.id)}>Relocate…</Button>
            <Button size="sm" variant="destructive" className="max-md:h-11" data-testid="remove-btn" onClick={() => onRemove(repo)}>Remove</Button>
          </div>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-2" role="group" aria-label="Issue counts">
            <Stat label="Ready" value={repo.counts.ready} />
            <Stat label="Running" value={repo.counts.running} tone="active" />
            <Stat label="Failed" value={repo.counts.failed} tone="fail" />
          </div>
          <div className="grid grid-cols-3 gap-2" role="group" aria-label="Pull requests">
            <Stat label="Needs review" value={repo.counts.needs_review ?? 0} tone="ok" />
            <Stat label="Merging" value={repo.counts.merging ?? 0} tone="active" />
            <Stat label="Merge failed" value={repo.counts.merge_failed ?? 0} tone="fail" />
          </div>
          {(attention.length > 0 || brain > 0) && (
            <div className="flex flex-wrap items-center gap-2">
              {attention.length > 0 && (
                <p data-testid="repo-needs-you" className="inline-flex w-fit flex-wrap items-center gap-x-1.5 rounded-full bg-brand/10 px-2.5 py-1 text-xs font-medium text-brand ring-1 ring-brand/25 ring-inset">
                  <span aria-hidden className="size-1.5 rounded-full bg-brand" />
                  <span>Needs you: {attention.length}</span>
                  <span data-testid="repo-needs-you-kinds" className="font-normal opacity-80">{describeKinds(attention)}</span>
                </p>
              )}
              {brain > 0 && (
                <Link to={repoPath(repo.id, '/knowledge')} data-testid="repo-brain" className="relative z-10 inline-flex w-fit items-center rounded-full bg-muted px-2.5 py-1 text-xs font-medium outline-none ring-1 ring-border ring-inset hover:bg-muted/70 focus-visible:ring-3 focus-visible:ring-ring/50 max-md:py-2">
                  Brain: {brain} waiting
                </Link>
              )}
            </div>
          )}
          <WorkflowCountChips repo={repo.id} workflows={repo.workflows} link names />
          {repo.live.length > 0 && (
            <ul aria-label="Live runs" className="grid grid-cols-1 gap-0.5 border-t pt-2">
              {repo.live.map((r) => <LiveRun key={`${r.ticket}/${r.seq}`} repo={repo} run={r} now={now} />)}
            </ul>
          )}
        </>
      )}
    </article>
  )
}

function AddCard() {
  const open = useAddRepoDialog((s) => s.open)
  return (
    <button
      type="button"
      data-testid="add-repo-card"
      onClick={open}
      className="flex min-h-36 flex-col items-center justify-center gap-2 rounded-2xl border border-dashed p-5 text-sm font-medium text-muted-foreground outline-none transition-colors hover:border-foreground/30 hover:bg-muted/40 hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <span className="grid size-9 place-items-center rounded-full bg-muted"><PlusIcon className="size-4" aria-hidden /></span>
      Add repo
    </button>
  )
}

function Summary({ running, cap, repos, paused }: { running: number; cap: number; repos: number; paused: number }) {
  const pct = cap > 0 ? Math.min(100, (running / cap) * 100) : 0
  return (
    <div data-testid="overview-summary" className="flex flex-wrap items-center gap-x-8 gap-y-3 rounded-xl border bg-card px-4 py-3 shadow-[var(--shadow-card)]">
      <div className="min-w-[10rem] flex-1 sm:max-w-xs">
        <div className="flex items-baseline justify-between gap-2 text-sm">
          <span className="text-muted-foreground">Running</span>
          <span className="font-semibold tabular-nums" data-testid="summary-running">{running} <span className="font-normal text-muted-foreground">of {cap}</span></span>
        </div>
        <div role="progressbar" aria-label="Runs in progress" aria-valuemin={0} aria-valuemax={cap} aria-valuenow={running} className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted">
          <div className="h-full rounded-full bg-status-active transition-[width]" style={{ width: `${pct}%` }} />
        </div>
      </div>
      <div className="text-sm">
        <span className="font-semibold tabular-nums" data-testid="summary-repos">{repos}</span>
        <span className="text-muted-foreground"> {repos === 1 ? 'repo' : 'repos'}</span>
        {paused > 0 && <span className="text-muted-foreground"> · {paused} paused</span>}
      </div>
    </div>
  )
}

function Hero() {
  const open = useAddRepoDialog((s) => s.open)
  return (
    <div data-testid="overview-empty" className="mx-auto flex max-w-lg flex-col items-center px-2 py-16 text-center sm:py-24">
      <div className="mb-5 grid size-14 place-items-center rounded-2xl bg-brand/10 text-brand ring-1 ring-brand/20"><WorkflowIcon className="size-7" aria-hidden /></div>
      <h1 className="text-2xl font-semibold tracking-tight text-balance">Add your first repo</h1>
      <p className="mt-2 text-sm leading-relaxed text-muted-foreground text-balance">
        mifal turns your GitHub issues into pull requests: agents plan, code, test and review each issue in a workflow you design.
      </p>
      <Button className="mt-6 h-11 px-5 md:h-9" data-testid="hero-add-repo" onClick={open}><PlusIcon /> Add repo</Button>
    </div>
  )
}

function Skeletons() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true" aria-label="Loading repos">
      {[0, 1, 2].map((i) => (
        <div key={i} className="space-y-4 rounded-2xl border bg-card p-5">
          <div className="flex items-center gap-3"><Skeleton className="size-9 rounded-lg" /><div className="flex-1 space-y-2"><Skeleton className="h-4 w-1/2" /><Skeleton className="h-3 w-2/3" /></div></div>
          <Skeleton className="h-3 w-3/4" />
          <div className="grid grid-cols-4 gap-2">{[0, 1, 2, 3].map((j) => <Skeleton key={j} className="h-12" />)}</div>
        </div>
      ))}
    </div>
  )
}

export default function OverviewPage() {
  usePageTitle(['Repos'])
  const q = useRepos()
  const open = useAddRepoDialog((s) => s.open)
  const [removing, setRemoving] = useState<RepoSummary | null>(null)
  const repos = q.data?.repos ?? []
  const anyLive = repos.some((r) => r.live.length > 0)
  const now = useNow(anyLive)
  const empty = q.isSuccess && repos.length === 0

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
        {!empty && (
          <div className="mb-6 flex flex-wrap items-center gap-3">
            <div className="min-w-0 flex-1">
              <h1 className="text-2xl font-semibold tracking-tight">Repos</h1>
              <p className="mt-1 text-sm text-muted-foreground">Every repo mifal runs, live.</p>
            </div>
            <Button className="max-md:h-11" data-testid="overview-add-repo" onClick={open} disabled={!q.isSuccess}><PlusIcon /> Add repo</Button>
          </div>
        )}
        {q.isPending ? (
          <Skeletons />
        ) : q.isError ? (
          <div role="alert" data-testid="overview-error" className="flex flex-col items-center rounded-2xl border bg-card px-6 py-14 text-center">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive"><TriangleAlertIcon className="size-5" /></div>
            <h2 className="text-base font-semibold">Couldn’t load your repos</h2>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">{(q.error as Error).message || 'The server did not respond.'}</p>
            <Button variant="outline" className="mt-5" onClick={() => void q.refetch()} disabled={q.isFetching}>
              <RotateCwIcon className={q.isFetching ? 'animate-spin' : ''} /> Retry
            </Button>
          </div>
        ) : empty ? (
          <Hero />
        ) : (
          <div className="grid grid-cols-1 gap-6">
            <InboxSection />
            <Summary
              running={q.data.running_total}
              cap={q.data.max_concurrent_total}
              repos={repos.length}
              paused={repos.filter((r) => r.runtime?.state === 'paused').length}
            />
            <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2 lg:grid-cols-3" data-testid="repo-grid">
              {repos.map((r) => <RepoCard key={r.id} repo={r} now={now} onRemove={setRemoving} />)}
              <AddCard />
            </div>
          </div>
        )}
      </main>
      <RemoveRepoDialog repo={removing} onClose={() => setRemoving(null)} />
    </div>
  )
}
