import { ArrowLeftIcon } from 'lucide-react'
import { Link } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Skeleton } from '@/components/ui/skeleton'
import { ChallengerTabs } from './ChallengerTabs'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import type { ChallengeBudget } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { CapBanner } from './Banners'
import { PAID_STOPS } from './BudgetMeter'
import { isFeatureOff, useChallengeBudget } from './hooks'
import { dayLabel, meterLevel, usd } from './lib'

const KIND_LABEL: Record<string, string> = { look: 'Looks', fact_check: 'Fact checks', guess: 'Guesses', other: 'Other' }

function Bar({ value, max, tone = 'bg-primary' }: { value: number; max: number; tone?: string }) {
  return (
    <span className="block h-2 overflow-hidden rounded-full bg-muted" role="presentation">
      <i className={cn('block h-full rounded-full not-italic', tone)} style={{ width: `${max > 0 ? Math.min(100, (value / max) * 100) : 0}%` }} />
    </span>
  )
}

function Card({ title, children, testId }: { title: string; children: React.ReactNode; testId: string }) {
  return (
    <section data-testid={testId} aria-label={title} className="grid min-w-0 gap-3 rounded-xl border bg-card p-4 shadow-[var(--shadow-card)]">
      <h2 className="text-base font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  )
}

function Rows({ rows, empty }: { rows: { key: string; label: string; usd: number }[]; empty: string }) {
  const max = Math.max(0, ...rows.map((r) => r.usd))
  if (rows.length === 0) return <p className="text-sm text-muted-foreground">{empty}</p>
  return (
    <ul className="grid gap-2.5">
      {rows.map((r) => (
        <li key={r.key} className="grid gap-1">
          <span className="flex items-baseline justify-between gap-3 text-sm"><span className="min-w-0 truncate">{r.label}</span><span className="tabular-nums">{usd(r.usd)}</span></span>
          <Bar value={r.usd} max={max} />
        </li>
      ))}
    </ul>
  )
}

function Body({ b, repo }: { b: ChallengeBudget; repo: string }) {
  const level = meterLevel(b)
  const pct = b.cap_usd > 0 ? Math.min(100, (b.spent_usd / b.cap_usd) * 100) : 100
  const kinds = Object.entries(b.by_kind).map(([k, v]) => ({ key: k, label: KIND_LABEL[k] ?? k, usd: v }))
  const challenges = b.by_challenge.map((c, i) => ({ key: `${c.challenge_id ?? 'none'}-${i}`, label: c.title || (c.challenge_id != null ? `Challenge #${c.challenge_id}` : 'Not tied to a challenge'), usd: c.spent_usd }))
  const maxWeek = Math.max(b.cap_usd, ...b.weeks.map((w) => w.spent_usd))
  return (
    <div className="grid gap-4">
      <CapBanner budget={b} settingsTo="/settings#challenger" />
      <Card title="This week" testId="budget-week">
        <div className="grid gap-1.5" data-level={level} data-testid="budget-bar">
          <span className="flex items-baseline justify-between gap-2 text-sm">
            <span className="tabular-nums"><b className="text-lg">{usd(b.spent_usd)}</b> <span className="text-muted-foreground">of {usd(b.cap_usd)}</span></span>
            <span className={cn('text-xs text-muted-foreground', level === 'at' && 'font-medium text-destructive')}>{level === 'at' ? 'Paid work stopped' : `${usd(Math.max(0, b.remaining_usd))} left`}</span>
          </span>
          <span className="block h-3 overflow-hidden rounded-full bg-muted" role="presentation">
            <i className={cn('block h-full rounded-full not-italic', level === 'at' ? 'bg-destructive' : level === 'near' ? 'bg-amber-500' : 'bg-primary')} style={{ width: `${pct}%` }} />
          </span>
          <span className="text-xs text-muted-foreground">
            {b.reserved_usd > 0 ? `${usd(b.reserved_usd)} held by running jobs. ` : ''}Week of {dayLabel(b.week_starts_at)}, resets {dayLabel(b.resets_at)}. {PAID_STOPS}
          </span>
        </div>
      </Card>
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="By kind" testId="budget-by-kind"><Rows rows={kinds} empty="Nothing spent this week." /></Card>
        <Card title="By challenge" testId="budget-by-challenge"><Rows rows={challenges} empty="No challenge has cost anything this week." /></Card>
      </div>
      {b.cost_estimates && (
        <p className="min-w-0 text-sm break-words text-muted-foreground" data-testid="budget-cost-estimates">{b.cost_estimates.text}</p>
      )}
      <Card title="Ledger" testId="budget-ledger">
        {b.ledger.length === 0 ? (
          <p className="text-sm text-muted-foreground">No paid work this week.</p>
        ) : (
          <ul className="grid divide-y text-sm" aria-label="This week's paid jobs, newest first">
            {b.ledger.map((r, i) => (
              <li key={`${r.at}-${i}`} data-testid="ledger-row" className="grid gap-x-3 gap-y-0.5 py-2 first:pt-0 last:pb-0 md:grid-cols-[6rem_7rem_minmax(0,1fr)_6rem_5rem] md:items-baseline">
                <span className="text-xs text-muted-foreground">{dayLabel(r.at)}</span>
                <span>{KIND_LABEL[r.kind] ?? r.kind}</span>
                <span className="min-w-0 truncate text-muted-foreground">{r.title || (r.challenge_id != null ? `Challenge #${r.challenge_id}` : 'Not tied to a challenge')}</span>
                <span className="text-xs text-muted-foreground">{r.status === 'reserved' ? 'Held' : r.billing === 'subscription' ? 'Subscription' : 'API'}</span>
                <span className="tabular-nums md:text-right">{usd(r.amount_usd)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Past weeks" testId="budget-weeks">
        <ul className="grid gap-2" aria-label="Spend in past weeks against the cap">
          {[...b.weeks].reverse().map((w) => (
            <li key={w.week} className="grid grid-cols-[5.5rem_minmax(0,1fr)_4.5rem] items-center gap-3 text-sm">
              <span className="text-muted-foreground">{dayLabel(w.starts_at)}</span>
              <Bar value={w.spent_usd} max={maxWeek} tone={b.cap_usd > 0 && w.spent_usd >= b.cap_usd ? 'bg-destructive' : 'bg-primary'} />
              <span className="text-right tabular-nums">{usd(w.spent_usd)}</span>
            </li>
          ))}
        </ul>
      </Card>
      <p className="text-xs text-muted-foreground">
        Subscription work counts too: its amount is the measured cost, not a bill. <Link to={repoPath(repo, '/challenger')} className="underline underline-offset-2">Back to the board</Link>
      </p>
    </div>
  )
}

/** Spend against the weekly cap, by kind and by challenge, and the past weeks. Reached from the meter. */
export default function BudgetPage() {
  usePageTitle(['Challenger budget'])
  const repo = useRepoId()
  const q = useChallengeBudget(repo)
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6 sm:py-10">
        <Link to={repoPath(repo, '/challenger')} className="mb-3 inline-flex h-11 items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground md:h-8">
          <ArrowLeftIcon className="size-4" aria-hidden /> Challenger
        </Link>
        <PageHeader title="Budget" description="What the Challenger's paid work cost this week, against the cap you set." />
        <div className="-mt-3 mb-5"><ChallengerTabs repo={repo} current="budget" /></div>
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
