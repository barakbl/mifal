import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useMutation, useQuery } from '@tanstack/react-query'
import { AlertCircleIcon, FlagIcon, GaugeIcon, Loader2Icon, LogInIcon, PlayIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import { api, HttpError, qk } from '@/lib/api/client'
import type { DailyParticipant, DailyRecap } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { AgentIcon } from './AgentIcon'
import { windowLabel } from './format'
import { clock, sinceLabel } from './lib'
import { RecapLine } from './RecapSection'
import { useDailyUser } from './identity'

function whyText(blocked: string, recap: DailyRecap | null | undefined): string {
  if (blocked === 'no_participants') {
    const window = recap ? windowLabel(recap.since, recap.capped) : null
    const nothing = window ? `Nothing happened ${window === 'Last 7 days' ? 'in the last 7 days' : window.charAt(0).toLowerCase() + window.slice(1)}` : 'Nothing happened since the last daily'
    return `${nothing}, and no agent has an active ticket or run. Start a run from the board, then come back.`
  }
  if (blocked === 'usage_limit') return 'Claude’s usage limit is in effect, so a daily cannot start now. It can start when the limit ends.'
  return 'A daily cannot start now.'
}

function runText(p: DailyParticipant): string {
  if (p.run_status === 'waiting') return 'Waiting for a person'
  if (p.run_status === 'interrupted') return 'Interrupted'
  return p.in_progress ? `Running: ${p.node_name}` : 'Queued'
}

function ParticipantRow({ p }: { p: DailyParticipant }) {
  return (
    <li className="flex items-center gap-3 px-4 py-3" data-testid={`daily-participant-${p.key}`}>
      <span className="grid size-9 shrink-0 place-items-center rounded-full bg-muted"><AgentIcon name={p.node_name} className="size-4" /></span>
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
          {p.node_name}
          {p.ticket != null && <span className="rounded bg-muted px-1.5 py-0.5 text-xs tabular-nums">#{p.ticket}</span>}
        </p>
        <p className="truncate text-sm text-muted-foreground" title={p.title || `Run ${p.run_seq}`}>{p.title || `Run ${p.run_seq}`}</p>
      </div>
      <span className={p.in_progress ? 'shrink-0 text-xs text-brand' : 'shrink-0 text-xs text-muted-foreground'}>{runText(p)}</span>
    </li>
  )
}

/** The repo's Daily page: who would take part and Start (or Join when one is running). */
export default function DailyStartPage() {
  usePageTitle(['Daily'])
  const repo = useRepoId()
  const navigate = useNavigate()
  const [user, rename] = useDailyUser()
  const [name, setName] = useState(user.name)
  const preview = useQuery({ queryKey: qk.dailyPreview(repo), queryFn: () => api.dailyPreview(repo) })
  const who = { user_id: user.user_id, name: name.trim() || 'You' }

  const start = useMutation({
    mutationFn: () => { rename(who.name); return api.startDaily(repo, who) },
    onSuccess: (d) => navigate(repoPath(repo, `/daily/${d.id}`)),
  })
  const join = useMutation({
    mutationFn: (id: number) => { rename(who.name); return api.joinDaily(repo, id, who).then(() => id) },
    onSuccess: (id) => navigate(repoPath(repo, `/daily/${id}`)),
    // the daily may have ended meanwhile: read the preview again so the page can say so
    onError: () => { void preview.refetch() },
  })

  const data = preview.data
  const running = data?.running ?? null
  const blocked = data?.blocked ?? null
  const canStart = !!data && blocked === null
  // a refused start (409) names the daily that runs now: offer to join it instead of a retry that cannot work
  const startError = start.error instanceof HttpError && start.error.status === 409 ? 'A daily is already running in this repo.' : start.error?.message

  return (
    <div className="min-h-dvh pb-20 md:pb-0">
      <SiteHeader />
      <main className="mx-auto max-w-2xl px-4 py-8 sm:px-6 sm:py-10">
        <div className="flex flex-col items-center text-center">
          <span className="grid size-14 place-items-center rounded-full bg-brand text-brand-foreground"><FlagIcon className="size-6" aria-hidden /></span>
          <h1 className="mt-4 text-2xl font-semibold tracking-tight">Today’s daily</h1>
          <p className="mt-2 max-w-md text-sm text-muted-foreground">
            {running
              ? 'A daily is already running in this repo. Join it to follow along and post questions.'
              : 'The scrum master asks every agent with an active ticket or run for a report, answers you, then writes a summary.'}
          </p>
        </div>

        {preview.isLoading && (
          <div className="mt-8 space-y-3" data-testid="daily-loading" role="status" aria-label="Loading participants">
            <Skeleton className="h-11 w-full rounded-lg" />
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-16 w-full rounded-lg" />)}
          </div>
        )}

        {preview.isError && (
          <div className="mt-8"><LoadError title="Could not load the participants" error={preview.error} onRetry={() => void preview.refetch()} retrying={preview.isFetching} testId="daily-preview-error" /></div>
        )}

        {data && (
          <>
            {running && (
              <div className="mt-6 rounded-xl border border-brand/40 bg-brand/10 p-4" data-testid="daily-running">
                <p className="text-sm font-medium"><span className="mr-2 rounded-full border border-brand/40 px-2 py-0.5 text-xs text-brand">Live</span>
                  Started {clock(running.started_at)}{running.started_by ? ` by ${running.started_by}` : ''} · {sinceLabel(running.started_at)}
                </p>
                <p className="mt-1 text-sm text-muted-foreground">{running.participants} {running.participants === 1 ? 'agent' : 'agents'} in the daily</p>
              </div>
            )}

            <div className="mt-6 flex flex-col items-center gap-3">
              {!running && (
                <label className="flex w-full max-w-xs flex-col gap-1 text-left text-xs text-muted-foreground">
                  Your name in the daily
                  <input
                    value={name} maxLength={80} onChange={(e) => setName(e.target.value)} data-testid="daily-name"
                    className="h-9 rounded-lg border border-input bg-transparent px-2.5 text-base text-foreground outline-none focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm max-md:h-11"
                  />
                </label>
              )}
              {running ? (
                <Button size="lg" className="h-10 px-6 max-md:h-12 max-md:w-full" data-testid="daily-join" disabled={join.isPending} onClick={() => join.mutate(running.id)}>
                  {join.isPending ? <Loader2Icon className="animate-spin" /> : <LogInIcon />} Join daily
                </Button>
              ) : (
                <Button
                  size="lg" className="h-10 px-6 max-md:h-12 max-md:w-full" data-testid="daily-start" disabled={!canStart || start.isPending}
                  aria-describedby={blocked ? 'daily-why' : undefined} onClick={() => { start.reset(); start.mutate() }}
                >
                  {start.isPending ? <Loader2Icon className="animate-spin" /> : <PlayIcon />} {start.isPending ? 'Starting…' : 'Start the daily'}
                </Button>
              )}
              {blocked && blocked !== 'daily_running' && (
                <p id="daily-why" className="flex max-w-md items-start gap-2 text-sm text-muted-foreground" data-testid="daily-why">
                  <AlertCircleIcon className="mt-0.5 size-4 shrink-0" aria-hidden />{whyText(blocked, data?.recap)}
                </p>
              )}
              {join.isError && !running && (
                <div role="alert" className="flex w-full max-w-md flex-col items-center gap-2 rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-center text-sm" data-testid="daily-ended">
                  <p>That daily has ended.</p>
                  <Button variant="outline" size="sm" className="max-md:h-11" data-testid="daily-start-new" disabled={!canStart || start.isPending} onClick={() => { join.reset(); start.reset(); start.mutate() }}>
                    Start a new daily
                  </Button>
                </div>
              )}
              {((start.isError && !running) || (join.isError && running)) && (
                <div role="alert" className="flex w-full max-w-md flex-col items-center gap-2 rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-center text-sm" data-testid="daily-error">
                  <p>{join.isError && running ? `Could not join the daily. ${join.error.message}` : `Could not start the daily. ${startError ?? ''}`}</p>
                  <Button
                    variant="outline" size="sm" className="max-md:h-11" data-testid="daily-retry"
                    onClick={() => { if (join.isError && running) join.mutate(running.id); else { void preview.refetch(); start.mutate() } }}
                  >
                    Retry
                  </Button>
                </div>
              )}
              {!running && !blocked && (
                <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><GaugeIcon className="size-3.5" aria-hidden />Uses the shared 5-hour Claude limit.</p>
              )}
            </div>

            {data.recap && <RecapLine repo={repo} recap={data.recap} />}

            {data.participants.length > 0 && (
              <section className="mt-8" aria-labelledby="daily-who">
                <h2 id="daily-who" className="mb-2 text-sm font-medium">
                  {running ? 'In the daily' : 'Would take part'} <span className="font-normal text-muted-foreground">· {data.participants.length} {data.participants.length === 1 ? 'agent' : 'agents'}</span>
                </h2>
                <ul className="divide-y overflow-hidden rounded-xl border bg-card" data-testid="daily-participants">
                  {data.participants.map((p) => <ParticipantRow key={p.key} p={p} />)}
                </ul>
              </section>
            )}
          </>
        )}
        <p className="mt-8 text-center text-sm">
          <Link to={repoPath(repo, '/dailies')} className="text-primary hover:underline max-md:inline-flex max-md:items-center" data-testid="daily-history-link">Past dailies</Link>
        </p>
      </main>
    </div>
  )
}
