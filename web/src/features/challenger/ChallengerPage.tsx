import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowDownWideNarrowIcon, PlusIcon } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Navigate, useNavigate, useParams, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { useIsMobile } from '@/hooks/use-mobile'
import { usePageTitle } from '@/hooks/use-page-title'
import { api, qk } from '@/lib/api/client'
import type { Challenge, ChallengeState, ChallengeTarget } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CapBanner, DroppedBanner, IsOnBanner, LookFailedBanner, MadeBanner } from './Banners'
import { ChallengeCard } from './ChallengeCard'
import { ChallengeDrawer } from './ChallengeDrawer'
import { ChallengeThis } from './ChallengeThis'
import { ChallengerHeader } from './ChallengerHeader'
import { ChallengerMark } from './ChallengerMark'
import { TARGET_ICON } from './TargetTag'
import { isFeatureOff, useChallengeBudget, useChallengeDropped, useChallengeLastLook, useChallenges, useLook } from './hooks'
import { clearMadeCard, setCardLookError, useCardLookErrors, useMadeCard } from './lookStore'
import { byColumn, cardRef, COLUMN_CAPTION, COLUMN_LABEL, COLUMNS, filterCounts, headerNumbers, rankByCost, TARGET_LABEL, TARGETS } from './lib'

export const TOGGLE = 'mifal-1204-challenger'
/** Closed shows this many cards, then "Show N more" (#1312 D4). */
export const CLOSED_SHOWN = 6
const CHIP = 'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border border-input bg-background px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 aria-pressed:border-foreground aria-pressed:bg-foreground aria-pressed:text-background max-md:h-11'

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
      <ChallengerMark className="size-8 text-muted-foreground" aria-hidden />
      <h2 className="text-base font-semibold">The Challenger is off</h2>
      <p className="max-w-md text-sm text-muted-foreground">
        It doubts finished work and shows what should change. While it is off there are no looks and no fact checks; scorecards are still made for each finished run.
      </p>
      <Button type="button" onClick={() => turnOn.mutate()} disabled={turnOn.isPending} className="max-md:h-11" data-testid="challenger-turn-on">Turn on the Challenger</Button>
    </div>
  )
}

/** The cards of one column; Closed shows its newest few and "Show N more". */
interface Retry { errors: Record<number, string>; retry: (id: number) => void }

function ColumnCards({ s, cards, empty, now, opened, made, errors, retry }: { s: ChallengeState; cards: Challenge[]; empty: string; now: Date; opened?: number; made?: number } & Retry) {
  const [all, setAll] = useState(false)
  const shown = s === 'closed' && !all ? cards.slice(0, CLOSED_SHOWN) : cards
  if (cards.length === 0) return <p className="px-2 py-6 text-center text-sm text-muted-foreground" data-testid={`empty-${s}`}>{empty}</p>
  return (
    <>
      {shown.map((c) => <ChallengeCard key={c.id} c={c} now={now} selected={c.id === opened || c.id === made} error={errors[c.id]} onRetry={() => retry(c.id)} />)}
      {shown.length < cards.length && (
        <Button type="button" variant="outline" onClick={() => setAll(true)} data-testid="closed-show-more" className="max-md:h-11">Show {cards.length - shown.length} more</Button>
      )}
    </>
  )
}

function ColumnHead({ s, count }: { s: ChallengeState; count: number }) {
  return (
    <div className="flex items-baseline gap-2 px-1 pb-0.5">
      <h2 className="text-sm font-semibold">{COLUMN_LABEL[s]}</h2>
      <span className="text-xs text-muted-foreground tabular-nums">{count}</span>
      <p className="ml-auto truncate text-xs text-muted-foreground" data-testid={`caption-${s}`}>{COLUMN_CAPTION[s]}</p>
    </div>
  )
}

/** Five boxed columns, at least 248 px wide: a narrow window scrolls the board sideways. The page scrolls, not a column (#1312 D4). */
function Board({ list, empty, now, opened, made, errors, retry }: { list: Challenge[]; empty: string; now: Date; opened?: number; made?: number } & Retry) {
  const cols = byColumn(list)
  return (
    <div className="-mx-4 overflow-x-auto px-4 pb-3 sm:-mx-6 sm:px-6 md:mx-0 md:px-0" data-testid="challenger-board">
      <div className="grid min-w-max grid-cols-[repeat(5,minmax(248px,1fr))] items-start gap-3 md:min-w-0">
        {COLUMNS.map((s) => (
          <section key={s} aria-label={COLUMN_LABEL[s]} data-testid={`column-${s}`} className="grid min-w-0 content-start gap-2.5 rounded-xl border bg-muted/30 p-2.5">
            <ColumnHead s={s} count={cols[s].length} />
            <ColumnCards s={s} cards={cols[s]} empty={empty} now={now} opened={opened} made={made} errors={errors} retry={retry} />
          </section>
        ))}
      </div>
    </div>
  )
}

/** A phone: tabs of the five columns with counts, one column at a time, Your call first in view (#1312 D5). */
function PhoneBoard({ list, empty, now, opened, made, errors, retry }: { list: Challenge[]; empty: string; now: Date; opened?: number; made?: number } & Retry) {
  const cols = byColumn(list)
  const [tab, setTab] = useState<ChallengeState>('your_call')
  return (
    <div className="grid gap-3" data-testid="challenger-board" data-phone>
      <div role="tablist" aria-label="Columns" className="-mx-4 flex gap-1 overflow-x-auto border-b px-4" data-testid="column-tabs">
        {COLUMNS.map((s) => (
          <button
            key={s} type="button" role="tab" id={`coltab-${s}`} aria-selected={tab === s} aria-controls={`column-${s}`} data-testid={`coltab-${s}`} onClick={() => setTab(s)}
            className={cn('relative inline-flex min-h-11 shrink-0 items-center gap-1.5 px-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50', tab === s ? 'font-medium text-foreground after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-primary after:content-[""]' : 'text-muted-foreground')}
          >{COLUMN_LABEL[s]} <span className="tabular-nums opacity-80">{cols[s].length}</span></button>
        ))}
      </div>
      <section role="tabpanel" id={`column-${tab}`} aria-labelledby={`coltab-${tab}`} data-testid={`column-${tab}`} className="grid min-w-0 content-start gap-2.5">
        <p className="text-xs text-muted-foreground" data-testid={`caption-${tab}`}>{COLUMN_CAPTION[tab]}</p>
        <ColumnCards key={tab} s={tab} cards={cols[tab]} empty={empty} now={now} opened={opened} made={made} errors={errors} retry={retry} />
      </section>
    </div>
  )
}

function Ranked({ list, now, opened, errors, retry }: { list: Challenge[]; now: Date; opened?: number } & Retry) {
  return (
    <ol className="grid gap-2.5 md:mx-auto md:w-full md:max-w-3xl" data-testid="challenger-list" aria-label="Challenges by cost today">
      {rankByCost(list).map((c) => <li key={c.id}><ChallengeCard c={c} now={now} selected={c.id === opened} error={errors[c.id]} onRetry={() => retry(c.id)} /></li>)}
    </ol>
  )
}

/** The Challenger (docs/challenger.md): the board of challenges by state, or a list ranked by cost today. */
export default function ChallengerPage() {
  usePageTitle(['Challenger'])
  const repo = useRepoId()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const idParam = useParams().id
  const opened = idParam === undefined ? undefined : Number(idParam)
  const legacy = params.get('open') // an older link: `?open=<id>` is the address of the drawer now
  const mobile = useIsMobile()
  const target = TARGETS.find((t) => t === params.get('target')) as ChallengeTarget | undefined
  const byCost = params.get('view') === 'list'
  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(params)
    if (v) next.set(k, v)
    else next.delete(k)
    setParams(next, { replace: true })
  }

  const all = useChallenges(repo)
  const off = all.isError && isFeatureOff(all.error)
  const live = !off && !all.isPending
  const budget = useChallengeBudget(repo, live)
  const dropped = useChallengeDropped(repo, live)
  const lastLook = useChallengeLastLook(repo, live)
  const failedLook = lastLook.data?.outcome === 'failed' ? lastLook.data : null
  const errors = useCardLookErrors()
  const look = useLook(repo)
  const retry = (id: number) => look.mutate({ challenge_id: id }, {
    onSuccess: () => setCardLookError(id, null),
    onError: (e) => setCardLookError(id, e.message),
  })
  const madeNow = useMadeCard()
  const made = madeNow?.repo === repo ? madeNow.id : undefined
  useEffect(() => () => clearMadeCard(), [])
  const [now] = useState(() => new Date())
  const numbers = useMemo(() => headerNumbers(all.data ?? [], now), [all.data, now])
  const counts = useMemo(() => filterCounts(all.data ?? []), [all.data])
  const shown = useMemo(() => (all.data ?? []).filter((c) => !target || c.target === target), [all.data, target])
  const none = (all.data ?? []).length === 0

  if (legacy && /^\d+$/.test(legacy) && opened === undefined) {
    const rest = new URLSearchParams(params)
    rest.delete('open')
    const search = rest.toString()
    return <Navigate to={{ pathname: repoPath(repo, `/challenger/${legacy}`), search: search ? `?${search}` : '' }} replace />
  }
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-[90rem] px-4 py-6 sm:px-6 sm:py-8">
        <ChallengerHeader repo={repo} current="board" enabled={!off} />
        {all.isPending ? (
          <Skeleton className="h-64 w-full rounded-xl" data-testid="challenger-loading" aria-label="Loading challenges" />
        ) : off ? (
          <Off repo={repo} />
        ) : all.isError ? (
          <LoadError title="Couldn’t load the challenges" error={all.error as Error} onRetry={() => void all.refetch()} retrying={all.isFetching} />
        ) : (
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
            <div className="grid gap-3" aria-live="polite">
              {none && <IsOnBanner />}
              {made !== undefined && <MadeBanner id={cardRef(made)} onOpen={() => { navigate(repoPath(repo, `/challenger/${made}`)) }} />}
              {failedLook && <LookFailedBanner reason={failedLook.reason} spent={failedLook.cost_usd} />}
              {budget.data && <CapBanner budget={budget.data} settingsTo="/settings#challenger" />}
              <DroppedBanner dropped={dropped.data} />
            </div>
            <p className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted-foreground tabular-nums" data-testid="challenger-numbers">
              <span><b className="text-base text-foreground">{numbers.open}</b> open</span>
              <span><b className="text-base text-foreground">{numbers.waiting}</b> waiting for you</span>
              <span><b className="text-base text-foreground">{numbers.proven}</b> proven this month</span>
            </p>
            <div className="flex items-center gap-2 max-md:flex-col max-md:items-stretch">
              <div className="-mx-4 flex min-w-0 flex-1 gap-1.5 overflow-x-auto px-4 py-0.5 md:mx-0 md:px-0" role="group" aria-label="Filter by target" data-testid="challenger-filters">
                <button type="button" className={CHIP} aria-pressed={target === undefined} data-testid="filter-all" onClick={() => set('target', null)}>
                  All <span className="tabular-nums opacity-80" data-testid="count-all">{counts.all}</span>
                </button>
                {TARGETS.map((t) => {
                  const Icon = TARGET_ICON[t]
                  return (
                    <button key={t} type="button" className={CHIP} aria-pressed={target === t} data-testid={`filter-${t}`} onClick={() => set('target', target === t ? null : t)}>
                      <Icon className="size-4" aria-hidden />{TARGET_LABEL[t]} <span className="tabular-nums opacity-80" data-testid={`count-${t}`}>{counts[t]}</span>
                    </button>
                  )
                })}
              </div>
              <div className="flex shrink-0 gap-2 max-md:w-full">
                <button type="button" className={cn(CHIP, 'rounded-lg max-md:flex-1 max-md:justify-center')} aria-pressed={byCost} data-testid="view-list" onClick={() => set('view', byCost ? null : 'list')}>
                  <ArrowDownWideNarrowIcon className="size-4" aria-hidden /> By cost
                </button>
                <ChallengeThis repo={repo} className="max-md:h-11 max-md:flex-1" target={{ subject: 'a run', title: 'Challenge this…', suggestion: 'Why did the last run cost what it did?' }} label="Challenge this…" icon={<PlusIcon aria-hidden />} />
              </div>
            </div>
            {byCost && shown.length > 0
              ? <Ranked list={shown} now={now} opened={opened} errors={errors} retry={retry} />
              : mobile
                ? <PhoneBoard list={shown} empty={none ? 'Nothing to doubt yet' : 'Nothing here'} now={now} opened={opened} made={made} errors={errors} retry={retry} />
                : <Board list={shown} empty={none ? 'Nothing to doubt yet' : 'Nothing here'} now={now} opened={opened} made={made} errors={errors} retry={retry} />}
          </div>
        )}
      </main>
      {opened !== undefined && !off && <ChallengeDrawer id={opened} />}
    </div>
  )
}
