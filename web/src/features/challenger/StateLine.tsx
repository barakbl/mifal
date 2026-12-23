import { CheckCircle2Icon, ClockIcon, FlaskConicalIcon, Undo2Icon, UserIcon, XCircleIcon } from 'lucide-react'
import type { Challenge } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { useRepoId } from '@/lib/repo'
import { ChallengerMark } from './ChallengerMark'
import { useUndoChallenge } from './hooks'
import { closedLabel, columnOf, dayLabel, dayTimeLabel, doneByChallenger, waitingLine } from './lib'

const PILL: Record<string, string> = {
  Worked: 'border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-500/40 dark:bg-emerald-500/10 dark:text-emerald-300',
  'Did not work': 'border-red-300 bg-red-50 text-red-700 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-300',
  Dismissed: 'border-border bg-muted text-muted-foreground',
  'Not proven': 'border-border bg-muted/50 text-muted-foreground',
  Undone: 'border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-300',
}

/** The colored pill of a closed card (#1312 D10). */
export function OutcomePill({ c }: { c: Pick<Challenge, 'outcome' | 'effect'> }) {
  const label = closedLabel(c)
  return <span data-testid="outcome-pill" className={cn('inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium', PILL[label] ?? PILL.Dismissed)}>{label}</span>
}

/** Done by the Challenger: Undo reverses its own action. A refusal (undone already, the note changed since) is shown here. */
function DoneLine({ c }: { c: Challenge }) {
  const undo = useUndoChallenge(useRepoId())
  return (
    <div className="grid gap-1.5" data-testid="card-footer">
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-2"><ChallengerMark className="size-4 shrink-0 text-muted-foreground" aria-hidden /><span>Done by Challenger{c.effect?.due_at && ` · Undo until ${dayLabel(c.effect.due_at)}`}</span></span>
        <Button type="button" variant="outline" size="sm" disabled={undo.isPending} onClick={() => undo.mutate(c.id)} data-testid="card-undo" className="relative z-10 shrink-0 max-md:h-11">
          <Undo2Icon aria-hidden /> {undo.isPending ? 'Undoing…' : 'Undo'}
        </Button>
      </div>
      {undo.isError && <p role="alert" className="text-destructive" data-testid="card-undo-error">{undo.error.message}</p>}
    </div>
  )
}

/** The state line of a card, below its thin rule: where the card stands and what happens next (#1312 D10). Never a verdict before the test. */
export function StateLine({ c, now }: { c: Challenge; now: Date }) {
  const row = 'flex items-center gap-2'
  const icon = 'size-4 shrink-0 text-muted-foreground'
  const col = columnOf(c)
  let body: React.ReactNode
  switch (col) {
    case 'new':
      body = <p className={row} data-testid="card-footer">Opened {dayLabel(c.created_at)}</p>
      break
    case 'testing':
      body = <p className={row} data-testid="card-footer"><FlaskConicalIcon className={icon} aria-hidden />{c.fact_check?.at ? `Fact check ran ${dayTimeLabel(c.fact_check.at)}` : 'Pulling data'}</p>
      break
    case 'your_call':
      body = <p className={cn(row, 'font-medium text-foreground')} data-testid="card-footer"><ClockIcon className={icon} aria-hidden />{waitingLine(c, now)}</p>
      break
    case 'applied':
      if (doneByChallenger(c)) { body = <DoneLine c={c} />; break }
      body = (
        <p className={row} data-testid="card-footer">
          <UserIcon className={icon} aria-hidden />
          <span>Applied by you{c.linked_ticket != null && ` · #${c.linked_ticket}`}{c.effect?.due_at && ` · judged ${dayLabel(c.effect.due_at)}`}</span>
        </p>
      )
      break
    case 'closed': {
      const when = c.effect?.undone_at ?? c.updated_at
      const Icon = c.outcome === 'worked' ? CheckCircle2Icon : XCircleIcon
      body = <p className="flex items-center justify-between gap-2" data-testid="card-footer"><OutcomePill c={c} /><span className="sr-only"><Icon aria-hidden /></span><span className="text-muted-foreground tabular-nums">{dayLabel(when)}</span></p>
      break
    }
  }
  return <div className="border-t pt-2.5 text-xs text-muted-foreground" data-testid="card-state">{body}</div>
}
