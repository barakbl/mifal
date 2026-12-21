import { CheckCircle2Icon, CircleDashedIcon, FlaskConicalIcon, HourglassIcon, PlayCircleIcon, Undo2Icon, UserRoundIcon, XCircleIcon } from 'lucide-react'
import { Link, useLocation } from 'react-router'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { Challenge } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { repoPath, useRepoId } from '@/lib/repo'
import { useUndoChallenge } from './hooks'
import { cardRef, costLabel, dayLabel, doneByChallenger, EVIDENCE_LABEL, OUTCOME_LABEL, TARGET_LABEL } from './lib'

const OUTCOME_TONE: Record<string, string> = {
  worked: 'text-emerald-700 dark:text-emerald-400',
  did_not_work: 'text-destructive',
  dismissed: 'text-muted-foreground',
  not_proven: 'text-amber-700 dark:text-amber-400',
}

/** Done by the Challenger: Undo reverses the own action. A refusal (undone already, the note changed since) is shown on the card. */
function DoneFooter({ c }: { c: Challenge }) {
  const undo = useUndoChallenge(useRepoId())
  return (
    <div className="relative z-10 grid gap-1.5 text-xs" data-testid="card-footer">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-1.5"><PlayCircleIcon className="size-3.5 shrink-0 text-primary" aria-hidden /> Done by the Challenger · {dayLabel(c.updated_at)}</span>
        <Button type="button" variant="outline" size="sm" disabled={undo.isPending} onClick={() => undo.mutate(c.id)} data-testid="card-undo" className="max-md:h-11">
          <Undo2Icon aria-hidden /> {undo.isPending ? 'Undoing…' : 'Undo'}
        </Button>
      </div>
      {undo.isError && <p role="alert" className="text-destructive" data-testid="card-undo-error">{undo.error.message}</p>}
    </div>
  )
}

/** The state footer: where the card stands and what happens next. Never a verdict before the test. */
function Footer({ c }: { c: Challenge }) {
  const row = 'flex items-start gap-1.5 text-xs'
  const icon = 'mt-0.5 size-3.5 shrink-0'
  switch (c.state) {
    case 'new':
      return <p className={cn(row, 'text-muted-foreground')} data-testid="card-footer"><CircleDashedIcon className={icon} aria-hidden /> <span>New: waiting for a look or a test.</span></p>
    case 'testing':
      return (
        <p className={cn(row, 'text-muted-foreground')} data-testid="card-footer">
          <FlaskConicalIcon className={icon} aria-hidden />
          <span>Testing: a fact check is running.{c.linked_fact_checks.length > 0 && ` ${c.linked_fact_checks.length} written.`}</span>
        </p>
      )
    case 'your_call':
      return <p className={cn(row, 'font-medium text-foreground')} data-testid="card-footer"><HourglassIcon className={cn(icon, 'text-primary')} aria-hidden /> <span>Your call: waiting for you.</span></p>
    case 'applied':
      if (doneByChallenger(c)) return <DoneFooter c={c} />
      return (
        <p className={cn(row, 'text-muted-foreground')} data-testid="card-footer">
          <UserRoundIcon className={icon} aria-hidden />
          <span>Applied by you · {dayLabel(c.updated_at)}{c.linked_ticket != null && ` · ticket #${c.linked_ticket}`}</span>
        </p>
      )
    case 'closed': {
      const o = c.outcome
      const Icon = o === 'worked' ? CheckCircle2Icon : XCircleIcon
      return (
        <p className={cn(row, 'font-medium', o ? OUTCOME_TONE[o] : '')} data-testid="card-footer">
          <Icon className={icon} aria-hidden />
          <span>Closed: {o ? OUTCOME_LABEL[o].toLowerCase() : 'no outcome'} · {dayLabel(c.updated_at)}</span>
        </p>
      )
    }
  }
}

/** One challenge on the board or in the ranked list: short. The facts, the fact check and "the ugly part" are in the drawer it opens. */
export function ChallengeCard({ c }: { c: Challenge }) {
  const repo = useRepoId()
  const location = useLocation()
  const owner = c.target === 'owner'
  return (
    <article
      data-testid={`challenge-${c.id}`}
      data-state={c.state}
      className={cn('relative grid min-w-0 gap-2 rounded-xl border bg-card p-3.5 shadow-[var(--shadow-card)] focus-within:ring-2 focus-within:ring-ring/60 hover:border-primary/40', owner && 'border-primary/30')}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge variant={owner ? 'default' : 'secondary'} data-testid="card-target">{owner ? 'About you' : TARGET_LABEL[c.target]}</Badge>
        <span className="font-mono text-xs text-muted-foreground" data-testid="card-id">{cardRef(c.id)}</span>
        <Badge variant="outline" data-testid="card-evidence">{EVIDENCE_LABEL[c.evidence_level] ?? `Level ${c.evidence_level}`}</Badge>
        <span className="ml-auto text-xs font-medium tabular-nums text-foreground" data-testid="card-cost">{costLabel(c)}</span>
      </div>
      <h3 className="text-sm leading-snug font-semibold text-balance" data-testid="card-title">
        <Link
          to={{ pathname: repoPath(repo, `/challenger/${c.id}`), search: location.search }} state={{ fromBoard: true }}
          className="rounded-sm outline-none hover:underline focus-visible:underline after:absolute after:inset-0 after:rounded-xl after:content-['']"
        >{c.title}</Link>
      </h3>
      <p className="line-clamp-3 text-xs text-muted-foreground" data-testid="card-summary">{c.plain.summary}</p>
      <Footer c={c} />
    </article>
  )
}
