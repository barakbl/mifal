import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2Icon, CircleSlashIcon, EyeIcon, RotateCcwIcon, XCircleIcon } from 'lucide-react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { ChallengeCard } from '@/features/challenger/ChallengeCard'
import { MarkTile } from '@/features/challenger/ChallengerMark'
import { dayLabel } from '@/features/challenger/lib'
import { useFeature } from '@/features/toggles/useFeature'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import type { RunStatus } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useRunChallenges, useScorecard } from './hooks'
import { plural, rows, SETTLED_LABEL, type Count, type ViewRows } from './lib/challengerView'

const SCORED: RunStatus[] = ['succeeded', 'failed']

/** `n` as text; unknown (null) reads "unknown", never an empty cell. */
const show = (n: Count, fmt: (n: number) => string = String) => (n === null ? 'unknown' : fmt(n))

const HEAD = {
  clean: { icon: CheckCircle2Icon, title: 'Clean pass', tone: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/10 dark:text-emerald-300' },
  rework: { icon: RotateCcwIcon, title: 'Passed with rework', tone: 'border-border bg-muted text-foreground' },
  failed: { icon: XCircleIcon, title: 'Failed', tone: 'border-red-300 bg-red-50 text-red-700 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-300' },
} as const

/** The roles of the cost bar, in the colors of the legend; an unknown role is grey. */
const ROLE: Record<string, { label: string; dot: string }> = {
  planner: { label: 'Planner', dot: 'bg-blue-600' }, coder: { label: 'Coder', dot: 'bg-foreground' }, reviewer: { label: 'Reviewers', dot: 'bg-muted-foreground' }, check: { label: 'Checker', dot: 'bg-red-600' },
}

function Pill({ v }: { v: ViewRows }) {
  const h = HEAD[v.verdict]
  const Icon = h.icon
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
      <h3 className={cn('inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-sm font-medium', h.tone)} data-testid="challenger-verdict" data-verdict={v.verdict}>
        {v.verdict === 'failed' && <Icon className="size-3.5 shrink-0" aria-hidden />}{h.title}
      </h3>
      {v.verdict === 'failed' && v.failed?.cls && <code className="font-mono text-sm font-semibold">{v.failed.cls}</code>}
      {v.verdict !== 'clean' && v.verdict !== 'failed' && v.reworkShare !== null && <span className="text-sm text-muted-foreground">{Math.round(v.reworkShare * 100)}% of the cost was rework</span>}
    </div>
  )
}

function Box({ children, testId }: { children: React.ReactNode; testId: string }) {
  return <dl className="grid gap-2 rounded-lg border p-3 text-sm sm:grid-cols-[6.5rem_minmax(0,1fr)] sm:gap-x-3" data-testid={testId}>{children}</dl>
}
const Dt = ({ children }: { children: React.ReactNode }) => <dt className="text-muted-foreground">{children}</dt>

function FailedBox({ v, repo }: { v: ViewRows; repo: string }) {
  const f = v.failed
  if (!f) return null
  const seen = f.seen
  return (
    <Box testId="challenger-failed">
      <Dt>Class</Dt><dd className="min-w-0 font-mono break-words">{f.cls ?? 'unknown'}</dd>
      <Dt>First cause</Dt><dd className="min-w-0 font-mono break-all" data-testid="cv-cause">{f.cause ?? 'unknown'}</dd>
      <Dt>Seen before</Dt>
      <dd className="min-w-0" data-testid="cv-seen">
        {seen == null ? 'Earlier times: unknown' : seen.count === 0 ? 'First time' : <><b>{plural(seen.count, 'time')}</b> in {seen.days} days</>}
        {seen && seen.runs.length > 0 && (
          <span className="mt-2 flex flex-wrap gap-1.5">
            {seen.runs.map((r) => (
              <Link key={`${r.ticket}/${r.seq}`} to={repoPath(repo, `/runs/${r.ticket}/${r.seq}`)} data-action="nav" className="inline-flex min-h-11 items-center rounded border px-1.5 py-0.5 text-xs hover:bg-muted sm:min-h-0">#{r.ticket} · {dayLabel(r.finished_at)}</Link>
            ))}
          </span>
        )}
      </dd>
    </Box>
  )
}

function Tile({ label, value, sub, testId }: { label: string; value: React.ReactNode; sub?: string; testId: string }) {
  return (
    <div className="grid content-start gap-0.5 p-3" data-testid={testId}>
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="text-lg font-semibold">{value}</span>
      {sub && <span className="text-xs text-muted-foreground">{sub}</span>}
    </div>
  )
}

function CostBar({ v }: { v: ViewRows }) {
  const total = v.byRole.reduce((n, [, usd]) => n + usd, 0)
  return (
    <div className="grid gap-1.5" data-testid="cv-cost">
      <div className="flex items-baseline justify-between"><span className="text-sm">Cost by role</span><b className="tabular-nums">{show(v.costUsd, formatCost)}</b></div>
      {v.byRole.length === 0 ? <p className="text-sm text-muted-foreground">unknown</p> : (
        <>
          <div className="flex h-2.5 overflow-hidden rounded-full bg-muted" role="img" aria-label="Cost by role">
            {v.byRole.map(([role, usd]) => <i key={role} className={cn('block h-full not-italic', ROLE[role]?.dot ?? 'bg-muted-foreground/60')} style={{ width: `${total > 0 ? (usd / total) * 100 : 0}%` }} />)}
          </div>
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
            {v.byRole.map(([role, usd]) => <li key={role} className="inline-flex items-center gap-1.5"><i className={cn('size-2 rounded-sm', ROLE[role]?.dot ?? 'bg-muted-foreground/60')} />{ROLE[role]?.label ?? role} {formatCost(usd)}</li>)}
          </ul>
        </>
      )}
    </div>
  )
}

function Frame({ children, state, right }: { children: React.ReactNode; state: string; right?: string }) {
  return (
    <section className="grid gap-3 rounded-xl border bg-card p-4" data-testid="challenger-view" data-state={state} aria-label="Challenger's view">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2.5"><MarkTile size="sm" /><h2 className="text-sm font-semibold @lg:whitespace-nowrap">Challenger's view</h2></div>
        {right && <span className="text-xs text-muted-foreground">{right}</span>}
      </div>
      {children}
    </section>
  )
}

export function ChallengerView({ ticket, seq, status }: { ticket: string; seq: number; status: RunStatus }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const on = useFeature('mifal-1204-challenger') === true
  const finished = SCORED.includes(status)
  const card = useScorecard(ticket, seq, on && finished)
  const looks = useRunChallenges(on && finished)
  const make = useMutation({
    mutationFn: () => api.makeScorecard(repo, ticket, seq),
    onSuccess: (out) => { qc.setQueryData(qk.scorecard(repo, ticket, seq), out) },
    onError: (e: Error) => toast.error('Could not make the scorecard', { description: e.message }),
  })
  if (!on || !finished || card.isPending) return null
  if (card.isError) {
    return (
      <Frame state="error">
        <p role="alert" className="text-sm text-status-fail-text">error: could not load the scorecard. next: reload the page; {(card.error as Error).message}</p>
      </Frame>
    )
  }
  if (card.data === null) {
    return (
      <Frame state="not-scored">
        <p className="flex items-start gap-2 text-sm text-muted-foreground" data-testid="challenger-not-scored">
          <CircleSlashIcon className="mt-0.5 size-4 shrink-0" aria-hidden />Not scored: this run has no scorecard.
        </p>
        <Button type="button" variant="outline" size="sm" disabled={make.isPending} onClick={() => make.mutate()} data-testid="make-scorecard" className="justify-self-start max-md:h-11">
          {make.isPending ? 'Making…' : 'Make scorecard · free'}
        </Button>
      </Frame>
    )
  }
  const v = rows(card.data.scorecard, card.data.seen_before)
  const look = (looks.data ?? []).find((c) => c.evidence.some((e) => e.type === 'run' && e.ref === `${ticket}/${seq}`))
  return (
    <Frame state={v.verdict} right="Scorecard · no model · $0.00">
      <Pill v={v} />
      {v.verdict === 'failed' ? <FailedBox v={v} repo={repo} /> : v.verdict === 'rework' && (
        <Box testId="cv-origin">
          <Dt>Rework started</Dt><dd className="min-w-0">{v.originLabel ?? 'unknown'}</dd>
        </Box>
      )}
      <div className="grid grid-cols-2 divide-x divide-y overflow-hidden rounded-lg border [&>*:nth-child(-n+2)]:border-t-0 [&>*:nth-child(odd)]:border-l-0" data-testid="cv-tiles">
        <Tile testId="cv-plan" label="Plan rounds" value={show(v.planRounds)} />
        <Tile testId="cv-questions" label="Questions" value={show(v.questions.asked)} sub={v.questions.asked && v.questions.by.length > 0 ? `settled by ${v.questions.by.map(([k, n]) => `${SETTLED_LABEL[k] ?? k} ${n}`).join(', ')}` : undefined} />
        <Tile testId="cv-code" label="Code rounds" value={show(v.codeRounds)} />
        <Tile testId="cv-checks" label="Failed checks" value={show(v.failedChecks.total)} sub={v.failedChecks.total ? v.failedChecks.by.map(([k, n]) => `${k} ${n}`).join(', ') : undefined} />
        <Tile testId="cv-review" label="Review rounds" value={show(v.reviewRounds)} />
        <Tile testId="cv-serious" label="Serious findings" value={v.serious ? v.serious.total : 'unknown'} sub={v.serious && v.serious.total > 0 ? v.serious.outcomes.map(([k, n]) => `${n} ${k.replaceAll('_', ' ')}`).join(', ') || 'open' : undefined} />
        <Tile testId="cv-help" label="Who helped" value={v.help.total === null ? 'unknown' : v.help.total === 0 ? 'nobody' : v.help.parts.filter(([, n]) => n).map(([k, n]) => `${k} ${n}`).join(', ')} />
        <Tile testId="cv-share" label="Rework share" value={v.reworkShare === null ? 'unknown' : `${Math.round(v.reworkShare * 100)}%`} />
      </div>
      <CostBar v={v} />
      {look && (
        <div className="grid gap-2 rounded-xl border p-3" data-testid="cv-look">
          <h3 className="flex items-center gap-2 text-sm font-semibold"><EyeIcon className="size-4 shrink-0" aria-hidden />The Challenger looked · {dayLabel(look.created_at)}</h3>
          <p className="text-sm text-muted-foreground">It opened a challenge from this run:</p>
          <ChallengeCard c={look} />
        </div>
      )}
    </Frame>
  )
}
