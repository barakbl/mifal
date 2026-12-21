import { CheckCircle2Icon, CircleSlashIcon, RotateCcwIcon, XCircleIcon } from 'lucide-react'
import { Link } from 'react-router'
import { ChallengerFooter } from '@/features/challenger/ChallengerLinks'
import { useFeature } from '@/features/toggles/useFeature'
import type { RunStatus } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useRunChallenges, useScorecard } from './hooks'
import { plural, rows, SETTLED_LABEL, type Count, type ViewRows } from './lib/challengerView'

const SCORED: RunStatus[] = ['succeeded', 'failed']

/** `n` as text; unknown (null) reads "unknown", never an empty cell. */
const show = (n: Count, fmt: (n: number) => string = String) => (n === null ? 'unknown' : fmt(n))

function Row({ label, children, testId }: { label: string; children: React.ReactNode; testId: string }) {
  return (
    <div className="flex flex-col gap-0.5 py-2 sm:flex-row sm:items-baseline sm:gap-4" data-testid={testId}>
      <dt className="shrink-0 text-xs text-muted-foreground sm:w-36">{label}</dt>
      <dd className="min-w-0 break-words text-sm">{children}</dd>
    </div>
  )
}

const HEAD = {
  clean: { icon: CheckCircle2Icon, title: 'Clean pass', tone: 'text-status-ok-text' },
  rework: { icon: RotateCcwIcon, title: 'Passed with rework', tone: 'text-status-warn-text' },
  failed: { icon: XCircleIcon, title: 'Failed', tone: 'text-status-fail-text' },
} as const

function Verdict({ v }: { v: ViewRows }) {
  const h = HEAD[v.verdict]
  const Icon = h.icon
  return (
    <div className="space-y-1">
      <h3 className={cn('flex items-center gap-2 text-sm font-semibold', h.tone)} data-testid="challenger-verdict" data-verdict={v.verdict}>
        <Icon className="size-4 shrink-0" aria-hidden />{h.title}
        {v.verdict !== 'clean' && v.reworkShare !== null && <span className="font-normal text-muted-foreground">· {Math.round(v.reworkShare * 100)}% of the cost was rework</span>}
      </h3>
      {v.failed && (
        <p className="text-sm" data-testid="challenger-failed">
          <span>Class: <strong>{v.failed.cls ?? 'unknown'}</strong></span>
          <span className="block break-words sm:inline sm:before:content-['_·_']">First cause: {v.failed.cause ?? 'unknown'}</span>
          <span className="block text-muted-foreground sm:inline sm:before:content-['_·_']">
            {v.failed.before === null ? 'Earlier times: unknown' : v.failed.before === 0 ? 'First time' : `Seen ${plural(v.failed.before, 'time')} before`}
          </span>
        </p>
      )}
    </div>
  )
}

export function ChallengerView({ ticket, seq, status }: { ticket: string; seq: number; status: RunStatus }) {
  const repo = useRepoId()
  const on = useFeature('mifal-1204-challenger') === true
  const finished = SCORED.includes(status)
  const card = useScorecard(ticket, seq, on && finished)
  const looks = useRunChallenges(on && finished)
  if (!on || !finished || card.isPending) return null
  if (card.isError) {
    return (
      <section className="rounded-xl border bg-card p-4 text-sm" data-testid="challenger-view" data-state="error" aria-label="Challenger's view">
        <p role="alert" className="text-status-fail-text">error: could not load the scorecard. next: reload the page; {(card.error as Error).message}</p>
      </section>
    )
  }
  if (card.data === null) {
    return (
      <section className="rounded-xl border border-dashed bg-card p-4" data-testid="challenger-view" data-state="not-scored" aria-label="Challenger's view">
        <h2 className="text-sm font-semibold">Challenger's view</h2>
        <p className="mt-1 flex items-start gap-2 text-sm text-muted-foreground" data-testid="challenger-not-scored">
          <CircleSlashIcon className="mt-0.5 size-4 shrink-0" aria-hidden />Not scored: this run is from before the Challenger.
        </p>
        <ChallengerFooter repo={repo} className="mt-2" />
      </section>
    )
  }
  const v = rows(card.data.scorecard)
  const look = (looks.data ?? []).find((c) => c.evidence.some((e) => e.type === 'run' && e.ref === `${ticket}/${seq}`))
  return (
    <section className="rounded-xl border bg-card p-4" data-testid="challenger-view" data-state={v.verdict} aria-label="Challenger's view">
      <h2 className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">Challenger's view</h2>
      <Verdict v={v} />
      <dl className="mt-2 divide-y">
        <Row label="Plan rounds" testId="cv-plan">
          {show(v.planRounds)}
          {v.questions.asked !== null && (
            <span className="text-muted-foreground"> · {plural(v.questions.asked, 'question')} asked{v.questions.by.length > 0 && `, settled by ${v.questions.by.map(([k, n]) => `${SETTLED_LABEL[k] ?? k} ${n}`).join(', ')}`}</span>
          )}
        </Row>
        <Row label="Code rounds" testId="cv-code">{show(v.codeRounds)}</Row>
        <Row label="Failed checks" testId="cv-checks">
          {v.failedChecks.total === null ? 'unknown' : v.failedChecks.total === 0 ? 'none' : `${v.failedChecks.total} (${v.failedChecks.by.map(([k, n]) => `${k} ${n}`).join(', ')})`}
        </Row>
        <Row label="Review rounds" testId="cv-review">
          {show(v.reviewRounds)}
          {v.serious && <span className="text-muted-foreground"> · {v.serious.total === 0 ? 'no serious findings' : `${plural(v.serious.total, 'serious finding')}: ${v.serious.outcomes.map(([k, n]) => `${n} ${k.replaceAll('_', ' ')}`).join(', ') || 'open'}`}</span>}
        </Row>
        <Row label="Who helped" testId="cv-help">
          {v.help.total === null ? 'unknown' : v.help.total === 0 ? 'nobody' : v.help.parts.filter(([, n]) => n).map(([k, n]) => `${k} ${n}`).join(', ')}
        </Row>
        <Row label="Cost by role" testId="cv-cost">
          {v.byRole.length === 0 ? show(null) : (
            <ul className="space-y-0.5">
              {v.byRole.map(([role, usd]) => <li key={role} className="flex justify-between gap-4 tabular-nums sm:justify-start"><span className="capitalize">{role}</span><span className="text-muted-foreground">{formatCost(usd)}</span></li>)}
              <li className="flex justify-between gap-4 border-t pt-0.5 font-medium tabular-nums sm:justify-start"><span>Total</span><span>{show(v.costUsd, formatCost)}</span></li>
            </ul>
          )}
        </Row>
      </dl>
      <p className="mt-2 text-sm text-muted-foreground" data-testid="cv-origin">
        {v.verdict === 'clean' ? 'No rework.' : v.originLabel ? `Rework started at ${v.originLabel}.` : 'Where the rework started: unknown.'}
      </p>
      {look && (
        <p className="mt-2 rounded-lg bg-muted/50 px-3 py-2 text-sm" data-testid="cv-look">
          After a look, the Challenger raised <Link to={repoPath(repo, '/challenger')} data-action="nav" className="font-medium underline-offset-2 hover:underline">{look.title}</Link> <span className="text-muted-foreground">({look.state.replaceAll('_', ' ')})</span>
        </p>
      )}
      <ChallengerFooter repo={repo} className="mt-3 border-t pt-2" />
    </section>
  )
}
