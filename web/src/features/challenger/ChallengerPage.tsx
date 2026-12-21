import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LayoutListIcon, Columns3Icon, ScaleIcon } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Navigate, useParams, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { useIsMobile } from '@/hooks/use-mobile'
import { usePageTitle } from '@/hooks/use-page-title'
import { api, qk } from '@/lib/api/client'
import type { Challenge, ChallengeTarget } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CapBanner, DroppedBanner, LookFailedBanner } from './Banners'
import { BudgetMeter } from './BudgetMeter'
import { ChallengeCard } from './ChallengeCard'
import { ChallengeDrawer } from './ChallengeDrawer'
import { ChallengeThis } from './ChallengeThis'
import { ChallengerTabs } from './ChallengerTabs'
import { isFeatureOff, useChallengeBudget, useChallengeDropped, useChallengeLastLook, useChallenges } from './hooks'
import { byColumn, COLUMN_CAPTION, COLUMN_LABEL, COLUMNS, filterCounts, headerNumbers, rankByCost, TARGET_LABEL, TARGETS } from './lib'

export const TOGGLE = 'mifal-1204-challenger'
const CHIP = 'inline-flex h-8 shrink-0 items-center rounded-full border border-input px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground max-md:h-11'

function Off({ repo }: { repo: string }) {
  const qc = useQueryClient()
  const turnOn = useMutation({
    mutationFn: () => api.setFeature(TOGGLE, { state: 'on' }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'challenges'] })
      void qc.invalidateQueries({ queryKey: qk.features() })
    },
    onError: (e: Error) => toast.error('Could not turn on the Challenger', { description: e.message }),
  })
  return (
    <div className="grid justify-items-center gap-3 rounded-xl border bg-card px-6 py-12 text-center" data-testid="challenger-off">
      <ScaleIcon className="size-8 text-muted-foreground" aria-hidden />
      <h2 className="text-base font-semibold">The Challenger is off</h2>
      <p className="max-w-md text-sm text-muted-foreground">
        It doubts finished work and shows what should change. While it is off there are no looks and no fact checks; scorecards are still made for each finished run.
      </p>
      <Button type="button" onClick={() => turnOn.mutate()} disabled={turnOn.isPending} className="max-md:h-11" data-testid="challenger-turn-on">Turn on the Challenger</Button>
    </div>
  )
}

function Empty({ filtered }: { filtered: boolean }) {
  return (
    <div className="grid justify-items-center gap-2 rounded-xl border border-dashed px-6 py-12 text-center" data-testid="challenger-empty">
      <ScaleIcon className="size-8 text-muted-foreground" aria-hidden />
      <h2 className="text-base font-semibold">{filtered ? 'Nothing here' : 'Nothing to doubt yet'}</h2>
      <p className="max-w-md text-sm text-muted-foreground">
        {filtered
          ? 'No challenge points at this target. Pick another one, or clear the filter.'
          : 'The Challenger is on. It looks at each run after it ends and raises a card when a pattern shows up in the data. It never touches a run in flight.'}
      </p>
    </div>
  )
}

function Board({ list }: { list: Challenge[] }) {
  const cols = byColumn(list)
  return (
    <div className="-mx-4 flex snap-x gap-3 overflow-x-auto px-4 pb-2 md:mx-0 md:grid md:grid-cols-5 md:overflow-visible md:px-0" data-testid="challenger-board">
      {COLUMNS.map((s) => (
        <section key={s} aria-label={COLUMN_LABEL[s]} data-testid={`column-${s}`} className="grid min-w-0 shrink-0 basis-[85%] snap-start content-start gap-2 md:basis-auto">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              {COLUMN_LABEL[s]} <span className="text-xs font-normal text-muted-foreground tabular-nums">{cols[s].length}</span>
            </h2>
            <p className="text-xs text-muted-foreground" data-testid={`caption-${s}`}>{COLUMN_CAPTION[s]}</p>
          </div>
          <div className="grid max-h-[calc(100dvh-20rem)] min-h-24 content-start gap-2 overflow-y-auto rounded-xl bg-muted/30 p-1.5 max-md:max-h-none">
            {cols[s].length === 0 ? <p className="px-2 py-3 text-xs text-muted-foreground">None</p> : cols[s].map((c) => <ChallengeCard key={c.id} c={c} />)}
          </div>
        </section>
      ))}
    </div>
  )
}

function Ranked({ list }: { list: Challenge[] }) {
  return (
    <ol className="grid gap-2.5 md:mx-auto md:max-w-3xl" data-testid="challenger-list" aria-label="Challenges by cost today">
      {rankByCost(list).map((c) => <li key={c.id}><ChallengeCard c={c} /></li>)}
    </ol>
  )
}

/** The Challenger (docs/challenger.md): the board of challenges by state, or a list ranked by cost today. */
export default function ChallengerPage() {
  usePageTitle(['Challenger'])
  const repo = useRepoId()
  const [params, setParams] = useSearchParams()
  const idParam = useParams().id
  const opened = idParam === undefined ? undefined : Number(idParam)
  const legacy = params.get('open') // an older link: `?open=<id>` is the address of the drawer now
  const mobile = useIsMobile()
  const target = TARGETS.find((t) => t === params.get('target')) as ChallengeTarget | undefined
  const view = params.get('view') === 'board' ? 'board' : params.get('view') === 'list' ? 'list' : mobile ? 'list' : 'board'
  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(params)
    if (v) next.set(k, v)
    else next.delete(k)
    setParams(next, { replace: true })
  }

  const all = useChallenges(repo)
  const off = all.isError && isFeatureOff(all.error)
  const budget = useChallengeBudget(repo, !off && !all.isPending)
  const dropped = useChallengeDropped(repo, !off && !all.isPending)
  const lastLook = useChallengeLastLook(repo, !off && !all.isPending)
  const failedLook = lastLook.data?.outcome === 'failed' ? lastLook.data : null
  const [now] = useState(() => new Date())
  const numbers = useMemo(() => headerNumbers(all.data ?? [], now), [all.data, now])
  const counts = useMemo(() => filterCounts(all.data ?? []), [all.data])
  const shown = useMemo(() => (all.data ?? []).filter((c) => !target || c.target === target), [all.data, target])

  if (legacy && /^\d+$/.test(legacy) && opened === undefined) {
    const rest = new URLSearchParams(params)
    rest.delete('open')
    const search = rest.toString()
    return <Navigate to={{ pathname: repoPath(repo, `/challenger/${legacy}`), search: search ? `?${search}` : '' }} replace />
  }
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-[96rem] px-4 py-8 sm:px-6 sm:py-10">
        <PageHeader title="Challenger" description="Doubts finished work and shows what should change. It never touches a run in flight.">
          {budget.data && <BudgetMeter repo={repo} budget={budget.data} />}
          {!off && !all.isPending && !all.isError && (
            <ChallengeThis repo={repo} className="max-md:h-11" target={{ subject: 'a run', title: 'Challenge this…', suggestion: 'Why did the last run cost what it did?' }} label="Challenge this…" />
          )}
        </PageHeader>
        <div className="-mt-3 mb-5"><ChallengerTabs repo={repo} current="board" /></div>
        {all.isPending ? (
          <Skeleton className="h-64 w-full rounded-xl" data-testid="challenger-loading" aria-label="Loading challenges" />
        ) : off ? (
          <Off repo={repo} />
        ) : all.isError ? (
          <LoadError title="Couldn’t load the challenges" error={all.error as Error} onRetry={() => void all.refetch()} retrying={all.isFetching} />
        ) : (
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
            <div className="grid gap-3" aria-live="polite">
              {failedLook && <LookFailedBanner reason={failedLook.reason} spent={failedLook.cost_usd} />}
              {budget.data && <CapBanner budget={budget.data} settingsTo="/settings#challenger" />}
              {dropped.data && <DroppedBanner count={dropped.data.dropped} />}
            </div>
            <p className="text-sm text-muted-foreground tabular-nums" data-testid="challenger-numbers">
              {numbers.open} open · {numbers.waiting} waiting for you · {numbers.proven} proven this month
            </p>
            <div className="flex items-center gap-2">
              <div className="-mx-4 flex min-w-0 flex-1 gap-1.5 overflow-x-auto px-4 md:mx-0 md:px-0" role="group" aria-label="Filter by target" data-testid="challenger-filters">
                <button type="button" className={CHIP} aria-pressed={target === undefined} data-testid="filter-all" onClick={() => set('target', null)}>
                  All <span className="ml-1.5 tabular-nums opacity-80" data-testid="count-all">{counts.all}</span>
                </button>
                {TARGETS.map((t) => (
                  <button key={t} type="button" className={CHIP} aria-pressed={target === t} data-testid={`filter-${t}`} onClick={() => set('target', target === t ? null : t)}>
                    {TARGET_LABEL[t]} <span className="ml-1.5 tabular-nums opacity-80" data-testid={`count-${t}`}>{counts[t]}</span>
                  </button>
                ))}
              </div>
              <div className="flex shrink-0 gap-1.5" role="group" aria-label="View">
                <button type="button" className={cn(CHIP, 'gap-1.5 max-sm:w-11 max-sm:justify-center max-sm:px-0')} aria-pressed={view === 'board'} data-testid="view-board" onClick={() => set('view', 'board')}>
                  <Columns3Icon className="size-4" aria-hidden /> <span className="max-sm:sr-only">Board</span>
                </button>
                <button type="button" className={cn(CHIP, 'gap-1.5 max-sm:w-11 max-sm:justify-center max-sm:px-0')} aria-pressed={view === 'list'} data-testid="view-list" onClick={() => set('view', 'list')}>
                  <LayoutListIcon className="size-4" aria-hidden /> <span className="max-sm:sr-only">By cost</span>
                </button>
              </div>
            </div>
            {shown.length === 0 ? <Empty filtered={Boolean(target)} /> : view === 'board' ? <Board list={shown} /> : <Ranked list={shown} />}
          </div>
        )}
      </main>
      {opened !== undefined && !off && <ChallengeDrawer id={opened} />}
    </div>
  )
}
