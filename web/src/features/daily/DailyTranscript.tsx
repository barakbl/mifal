import { BotIcon, FlagIcon, TriangleAlertIcon, UserIcon } from 'lucide-react'
import type { DailyEntry } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { ChallengerMark } from '@/features/challenger/ChallengerMark'
import { ChallengerSeat, seatIds } from './ChallengerSeat'
import { formatClock } from './format'

function Avatar({ kind, challenger = false }: { kind: DailyEntry['kind']; challenger?: boolean }) {
  if (challenger) return <span className="grid size-9 shrink-0 place-items-center rounded-full bg-brand/10 text-brand" aria-hidden><ChallengerMark className="size-4" /></span>
  const Icon = kind === 'scrum_master' ? FlagIcon : kind === 'user' ? UserIcon : kind === 'agent_failed' ? TriangleAlertIcon : BotIcon
  return (
    <span className={cn('grid size-9 shrink-0 place-items-center rounded-full', kind === 'scrum_master' ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground')}>
      <Icon className="size-4" aria-hidden />
    </span>
  )
}

function Entry({ e }: { e: DailyEntry }) {
  if (e.kind === 'system') {
    return (
      <li className="flex justify-center" data-testid="daily-entry-system">
        <span className="rounded-full bg-muted px-3 py-1 text-xs text-muted-foreground">{e.text}</span>
      </li>
    )
  }
  const mine = e.kind === 'user'
  const seat = e.kind === 'agent_report' ? seatIds(e.data ?? {}) : null // the Challenger speaks last and names challenges
  return (
    <li className={cn('flex gap-3', mine && 'flex-row-reverse')} data-testid={`daily-entry-${e.kind}`}>
      <Avatar kind={e.kind} challenger={seat !== null} />
      <div className={cn('min-w-0 max-w-[85%]', mine && 'text-right')}>
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          <span className="text-sm font-semibold text-foreground">{e.speaker || (mine ? 'You' : 'Agent')}</span>
          {e.ticket != null && <span className="rounded bg-muted px-1.5 py-0.5 tabular-nums">#{e.ticket}</span>}
          {e.kind === 'scrum_master' && <span className="rounded bg-primary/10 px-1.5 py-0.5 text-primary">Scrum master</span>}
          {seat && <span data-testid="seat-last">speaks last</span>}
          {e.in_progress && <span className="rounded bg-amber-500/10 px-1.5 py-0.5 text-amber-800 dark:text-amber-300">Progress so far</span>}
          <span className="tabular-nums">{formatClock(e.at)}</span>
        </p>
        <div
          className={cn(
            'mt-1 inline-block whitespace-pre-wrap break-words rounded-2xl border px-3 py-2 text-left text-sm',
            mine ? 'border-transparent bg-primary text-primary-foreground' : e.kind === 'scrum_master' ? 'bg-primary/5' : 'bg-card',
            e.kind === 'agent_failed' && 'border-destructive/40 bg-destructive/5 text-destructive',
          )}
        >
          {e.text}
          {seat && <ChallengerSeat ids={seat} />}
        </div>
      </div>
    </li>
  )
}

/** The saved conversation, read only. */
export function DailyTranscript({ entries }: { entries: DailyEntry[] }) {
  if (entries.length === 0) return <p className="py-10 text-center text-sm text-muted-foreground">Nothing was said in this daily.</p>
  return <ol className="space-y-4" aria-label="Transcript" data-testid="daily-transcript">{entries.map((e) => <Entry key={e.id} e={e} />)}</ol>
}
