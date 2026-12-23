import { TriangleAlertIcon } from 'lucide-react'
import { Link } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import type { ChallengeBudget, ChallengeBudgetKind } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CapBanner } from './Banners'
import { ChallengerHeader } from './ChallengerHeader'
import { isFeatureOff, useChallengeBudget } from './hooks'
import { chId, dayLabel, dayTimeLabel, usd } from './lib'

const KIND_LABEL: Record<string, string> = {
  look: 'Looks', fact_check: 'Writing fact checks', guess: 'Guesses', other: 'Other', fact_check_runs: 'Fact check runs', scorecards: 'Scorecards',
}
const WHAT_LABEL: Record<string, string> = { look: 'Look', fact_check: 'Writing fact check', guess: 'Guess', other: 'Other' }
/** By challenge shows this many, the rest is one line "other (N)". */
const TOP_CHALLENGES = 6

function Card({ title, aside, children, testId }: { title: string; aside?: string; children: React.ReactNode; testId: string }) {
  return (
    <section data-testid={testId} aria-label={title} className="min-w-0 overflow-hidden rounded-xl border bg-card shadow-[var(--shadow-card)]">
      <div className="flex items-baseline justify-between gap-3 border-b px-4 py-3">
        <h2 className="text-base font-semibold tracking-tight">{title}</h2>
        {aside && <span className="text-xs text-muted-foreground">{aside}</span>}
      </div>
      <div className="p-4">{children}</div>
    </section>
  )
}

const TH = 'pb-2 text-left text-xs font-medium text-muted-foreground'

/** The kinds of the week; an older server sends only `by_kind` (dollars), then the count and share are unknown. */
function kindsOf(b: ChallengeBudget): ChallengeBudgetKind[] {
  if (b.kinds) return b.kinds
  return Object.entries(b.by_kind).filter(([, v]) => v > 0).map(([kind, v]) => ({ kind, count: 0, spent_usd: v, share: b.spent_usd > 0 ? v / b.spent_usd : 0, free: false }))
}

function ByKind({ b }: { b: ChallengeBudget }) {
  const kinds = kindsOf(b)
  return (
    <Card title="By kind" aside={`${usd(b.spent_usd)} this week`} testId="budget-by-kind">
      {kinds.length === 0 ? <p className="text-sm text-muted-foreground">Nothing spent this week.</p> : (
        <table className="w-full text-sm">
          <thead><tr><th className={TH}>Kind</th><th className={cn(TH, 'text-right')}>Count</th><th className={cn(TH, 'pl-4 max-sm:hidden')}>Share</th><th className={cn(TH, 'text-right')}>Spent</th></tr></thead>
          <tbody className="divide-y">
            {kinds.map((k) => (
              <tr key={k.kind} data-testid="kind-row">
                <td className="py-2 pr-2">{KIND_LABEL[k.kind] ?? k.kind}{k.free && <span className="ml-1.5 text-xs text-muted-foreground">free</span>}</td>
                <td className="py-2 text-right tabular-nums">{k.count || ''}</td>
                <td className="w-1/3 py-2 pl-4 max-sm:hidden"><span className="block h-2 overflow-hidden rounded-full bg-muted" role="presentation"><i className="block h-full rounded-full bg-primary not-italic" style={{ width: `${Math.round(k.share * 100)}%` }} /></span></td>
                <td className="py-2 text-right tabular-nums">{usd(k.spent_usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}

function Ledger({ b }: { b: ChallengeBudget }) {
  return (
    <Card title="Ledger" aside={`${dayLabel(b.week_starts_at)} – ${dayLabel(new Date(new Date(b.resets_at).getTime() - 86_400_000))}`} testId="budget-ledger">
      {b.ledger.length === 0 ? <p className="text-sm text-muted-foreground">No paid work this week.</p> : (
        <table className="w-full text-sm">
          <thead><tr><th className={TH}>When</th><th className={TH}>What</th><th className={TH}>Challenge</th><th className={cn(TH, 'max-sm:hidden')}>Model</th><th className={cn(TH, 'text-right')}>Cost</th></tr></thead>
          <tbody className="divide-y">
            {b.ledger.map((r, i) => (
              <tr key={`${r.at}-${i}`} data-testid="ledger-row">
                <td className="py-2 pr-2 whitespace-nowrap max-sm:whitespace-normal">{dayTimeLabel(r.at)}</td>
                <td className="py-2 pr-2">{r.status === 'reserved' ? 'Held: ' : ''}{WHAT_LABEL[r.kind] ?? r.kind}</td>
                <td className="py-2 pr-2 font-mono text-xs">{r.challenge_id != null ? chId(r.challenge_id) : '–'}</td>
                <td className="py-2 pr-2 max-sm:hidden">{r.model || 'no model'}</td>
                <td className="py-2 text-right tabular-nums">{usd(r.amount_usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}

function ByChallenge({ b, repo }: { b: ChallengeBudget; repo: string }) {
  const top = b.by_challenge.slice(0, TOP_CHALLENGES)
  const rest = b.by_challenge.slice(TOP_CHALLENGES)
  return (
    <Card title="By challenge" testId="budget-by-challenge">
      {b.by_challenge.length === 0 ? <p className="text-sm text-muted-foreground">No challenge has cost anything this week.</p> : (
        <table className="w-full text-sm">
          <thead><tr><th className={TH}>Challenge</th><th className={cn(TH, 'text-right')}>Spent</th></tr></thead>
          <tbody className="divide-y">
            {top.map((c, i) => (
              <tr key={`${c.challenge_id ?? 'none'}-${i}`}>
                <td className="py-2 pr-3">
                  {c.challenge_id != null
                    ? <><Link to={repoPath(repo, `/challenger/${c.challenge_id}`)} className="text-brand hover:underline">{chId(c.challenge_id)}</Link> <span className="text-muted-foreground">{c.title}</span></>
                    : 'Not tied to a challenge'}
                </td>
                <td className="py-2 text-right whitespace-nowrap tabular-nums">{usd(c.spent_usd)}</td>
              </tr>
            ))}
            {rest.length > 0 && <tr data-testid="by-challenge-other"><td className="py-2">other ({rest.length})</td><td className="py-2 text-right tabular-nums">{usd(rest.reduce((n, c) => n + c.spent_usd, 0))}</td></tr>}
          </tbody>
        </table>
      )}
    </Card>
  )
}

/** The past weeks as standing bars with a dashed line at the cap; a week at the cap is red. */
function PastWeeks({ b }: { b: ChallengeBudget }) {
  const max = Math.max(b.cap_usd, ...b.weeks.map((w) => w.spent_usd), 1)
  const capAt = (b.cap_usd / max) * 100
  const last = b.weeks.length - 1
  return (
    <Card title="Past weeks" testId="budget-weeks">
      <div role="img" aria-label="Spend in past weeks against the cap" className="grid gap-1.5">
        <div className="relative h-44 pt-5">
          <div className="pointer-events-none absolute inset-x-0 z-10 border-t border-dashed border-muted-foreground/70" style={{ bottom: `calc((100% - 1.25rem) * ${capAt / 100})` }} data-testid="cap-line">
            <span className="absolute -top-4 right-0 text-[11px] text-muted-foreground">cap {usd(b.cap_usd)}</span>
          </div>
          <ul className="flex h-full items-end gap-2">
            {b.weeks.map((w) => {
              const atCap = b.cap_usd > 0 && w.spent_usd >= b.cap_usd
              return (
                <li key={w.week} data-testid="week-bar" data-at-cap={atCap || undefined} className="relative flex h-full min-w-0 flex-1 items-end">
                  <i className={cn('relative block w-full rounded-t not-italic', atCap ? 'bg-destructive' : 'bg-primary/70')} style={{ height: `calc((100% - 1.25rem) * ${w.spent_usd / max})` }}>
                    <span className="absolute -top-4 left-1/2 -translate-x-1/2 text-[11px] whitespace-nowrap tabular-nums text-muted-foreground">{usd(w.spent_usd)}</span>
                  </i>
                </li>
              )
            })}
          </ul>
        </div>
        <ul className="flex gap-2">
          {b.weeks.map((w, i) => <li key={w.week} className="min-w-0 flex-1 text-center text-[11px] whitespace-nowrap text-muted-foreground">{dayLabel(w.starts_at)}{i === last ? ' (now)' : ''}</li>)}
        </ul>
      </div>
    </Card>
  )
}

function Body({ b, repo }: { b: ChallengeBudget; repo: string }) {
  return (
    <div className="grid gap-4">
      <CapBanner budget={b} settingsTo="/settings#challenger" />
      {b.cost_estimates && <p className="min-w-0 text-sm break-words text-muted-foreground" data-testid="budget-cost-estimates">{b.cost_estimates.text}</p>}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <div className="grid min-w-0 gap-4"><ByKind b={b} /><Ledger b={b} /></div>
        <div className="grid min-w-0 gap-4"><ByChallenge b={b} repo={repo} /><PastWeeks b={b} /></div>
      </div>
      <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><TriangleAlertIcon className="size-3.5 shrink-0" aria-hidden />Subscription work counts too: its amount is the measured cost, not a bill.</p>
    </div>
  )
}

/** Spend against the weekly cap, by kind and by challenge, and the past weeks. A tab of the Challenger page. */
export default function BudgetPage() {
  usePageTitle(['Budget', 'Challenger'])
  const repo = useRepoId()
  const q = useChallengeBudget(repo)
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-[90rem] px-4 py-6 sm:px-6 sm:py-8">
        <ChallengerHeader repo={repo} current="budget" enabled={!(q.isError && isFeatureOff(q.error))} />
        {q.isPending ? (
          <Skeleton className="h-64 w-full rounded-xl" aria-label="Loading the budget" />
        ) : q.isError ? (
          isFeatureOff(q.error)
            ? <p className="rounded-xl border bg-card px-4 py-6 text-sm text-muted-foreground" data-testid="budget-off">The Challenger is off. <Link to={repoPath(repo, '/challenger')} className="inline-flex items-center underline underline-offset-2 pointer-coarse:min-h-11 pointer-coarse:min-w-11">Turn it on</Link> to see its budget.</p>
            : <LoadError title="Couldn’t load the budget" error={q.error as Error} onRetry={() => void q.refetch()} retrying={q.isFetching} />
        ) : (
          <Body b={q.data} repo={repo} />
        )}
      </main>
    </div>
  )
}
