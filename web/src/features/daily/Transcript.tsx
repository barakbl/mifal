import { memo, useCallback, useLayoutEffect, useRef, useState } from 'react'
import { ArrowDownIcon, ClockIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { DailyEntry, DailyState } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { ChallengerMark } from '@/features/challenger/ChallengerMark'
import { AgentIcon } from './AgentIcon'
import { ChallengerSeat, seatIds } from './ChallengerSeat'
import { clock } from './lib'

/** Rows rendered at first, and added by "Show earlier messages". Older rows stay in memory, not in the DOM. */
export const PAGE = 150
const NEAR_BOTTOM_PX = 80

function Avatar({ name, kind }: { name: string; kind: DailyEntry['kind'] }) {
  if (name.toLowerCase() === 'challenger') { // #1312 D25: the Challenger's sign is its picture
    return <span className="grid size-9 shrink-0 place-items-center rounded-full bg-brand/10 text-brand" aria-hidden><ChallengerMark className="size-4" /></span>
  }
  if (kind === 'user') {
    return <span className="grid size-9 shrink-0 place-items-center rounded-full border text-xs font-medium" aria-hidden>{name.slice(0, 2).toUpperCase()}</span>
  }
  return (
    <span className={cn('grid size-9 shrink-0 place-items-center rounded-full', kind === 'scrum_master' ? 'bg-brand text-brand-foreground' : 'bg-muted')} aria-hidden>
      <AgentIcon name={kind === 'scrum_master' ? 'scrum' : name} className="size-4" />
    </span>
  )
}

const Row = memo(function Row({ e, mine }: { e: DailyEntry; mine: boolean }) {
  if (e.kind === 'system') {
    return <li data-entry={e.id} className="py-1 text-center text-xs text-muted-foreground [content-visibility:auto] [contain-intrinsic-size:auto_64px]">{e.text}</li>
  }
  const failed = e.kind === 'agent_failed'
  const seat = e.kind === 'agent_report' ? seatIds(e.data ?? {}) : null // the Challenger speaks last and names challenges
  const timedOut = failed && (e.data.timed_out === true || /timed? ?out/i.test(e.text))
  const bubble =
    failed ? 'border border-destructive/40 bg-destructive/5'
    : e.kind === 'scrum_master' ? 'bg-brand/10'
    : e.kind === 'agent_report' ? 'border bg-card'
    : mine ? 'bg-brand text-brand-foreground' : 'bg-muted'
  return (
    <li data-entry={e.id} data-kind={e.kind} className={cn('flex gap-3 py-2 [content-visibility:auto] [contain-intrinsic-size:auto_64px]', mine && 'flex-row-reverse')}>
      <Avatar name={e.speaker || '?'} kind={e.kind} />
      <div className={cn('min-w-0 max-w-[85%] md:max-w-[75%]', mine && 'flex flex-col items-end')}>
        <p className="mb-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          <span className="text-sm font-medium text-foreground">{mine ? 'You' : e.speaker}</span>
          {e.ticket != null && <span className="rounded bg-muted px-1.5 py-0.5 tabular-nums">#{e.ticket}</span>}
          {e.in_progress && <span className="text-brand">in progress</span>}
          {seat && <span data-testid="seat-last">speaks last</span>}
          <time dateTime={e.at}>{clock(e.at)}</time>
        </p>
        <div role={failed ? 'status' : undefined} className={cn('whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2 text-sm', bubble)} data-testid={failed ? 'daily-failed' : undefined}>
          {failed && (
            <p className="mb-1 flex items-center gap-1.5 font-medium text-destructive"><ClockIcon className="size-4" aria-hidden />{timedOut ? 'Timed out' : 'No answer'}</p>
          )}
          {e.text}
          {seat && <ChallengerSeat ids={seat} />}
        </div>
      </div>
    </li>
  )
})

function Typing({ name }: { name: string }) {
  return (
    <div className="flex items-center gap-3 py-2" data-testid="daily-typing">
      <Avatar name={name} kind="agent_report" />
      <p className="text-sm text-muted-foreground">
        <span className="font-medium text-foreground">{name}</span> is speaking
        <span className="ml-1 inline-flex gap-0.5 align-middle" aria-hidden>
          {[0, 1, 2].map((i) => <span key={i} className="size-1 motion-safe:animate-pulse rounded-full bg-muted-foreground" style={{ animationDelay: `${i * 150}ms` }} />)}
        </span>
      </p>
    </div>
  )
}

/**
 * The chat stream. Shows the last `PAGE` entries; "Show earlier messages" prepends a page and keeps the row you were
 * reading in place. New entries follow the bottom only while you are within ~80 px of it, otherwise a pill offers them.
 */
/** A user entry is mine by its `data.user_id`; the name only decides for entries that carry no id. */
function isMine(e: DailyEntry, userId: string, userName: string): boolean {
  if (e.kind !== 'user') return false
  const id = e.data?.user_id
  return typeof id === 'string' ? id === userId : e.speaker === userName
}

export function Transcript({ entries, state, userId, userName, starting }: {
  entries: DailyEntry[]
  state: DailyState
  userId: string
  userName: string
  starting: boolean
}) {
  const [shown, setShown] = useState(PAGE)
  const [unseen, setUnseen] = useState(0)
  const box = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  const anchor = useRef<{ height: number; top: number } | null>(null)
  const lastId = useRef(0)
  const visible = entries.slice(Math.max(0, entries.length - shown))
  const hidden = entries.length - visible.length

  const onScroll = useCallback(() => {
    const el = box.current
    if (!el) return
    stick.current = el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_BOTTOM_PX
    if (stick.current) setUnseen(0)
  }, [])

  const toBottom = useCallback(() => {
    const el = box.current
    if (el) el.scrollTop = el.scrollHeight
    stick.current = true
    setUnseen(0)
  }, [])

  const showEarlier = () => {
    const el = box.current
    if (el) anchor.current = { height: el.scrollHeight, top: el.scrollTop }
    setShown((s) => s + PAGE)
  }

  // runs after every change of the rows: restore the anchor of a prepend, else follow the bottom or count the new ones
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    if (anchor.current) {
      el.scrollTop = anchor.current.top + (el.scrollHeight - anchor.current.height)
      anchor.current = null
      return
    }
    const newest = entries.length ? entries[entries.length - 1].id : 0
    const fresh = newest > lastId.current
    const first = lastId.current === 0
    lastId.current = newest
    if (stick.current || first) {
      el.scrollTop = el.scrollHeight
    } else if (fresh) {
      setUnseen((n) => n + 1)
    }
  }, [entries, shown, state.speaking])

  const waiting = state.waiting_for.filter((n) => n !== state.speaking)
  return (
    <div className="relative min-h-0 flex-1">
      <div ref={box} onScroll={onScroll} data-testid="daily-transcript" className="h-full overflow-y-auto overscroll-contain px-4 [overflow-anchor:none]">
        <div className="mx-auto max-w-3xl py-4">
          <header className="mb-4 text-center">
            <h1 className="text-lg font-semibold">Today’s daily</h1>
          </header>
          {hidden > 0 && (
            <div className="mb-2 text-center">
              <Button type="button" variant="outline" size="sm" data-testid="daily-earlier" onClick={showEarlier} className="max-md:h-11">
                Show earlier messages ({hidden})
              </Button>
            </div>
          )}
          {entries.length === 0 && starting && (
            <p className="py-10 text-center text-sm text-muted-foreground" role="status" data-testid="daily-starting">
              Starting the daily. The scrum master is about to open…
            </p>
          )}
          <ol aria-label="Daily transcript" aria-live="polite" aria-relevant="additions">
            {visible.map((e) => <Row key={e.id} e={e} mine={isMine(e, userId, userName)} />)}
          </ol>
          {state.speaking && <Typing name={state.speaking} />}
          {!state.speaking && waiting.length > 0 && (
            <p className="py-2 text-center text-sm text-muted-foreground" role="status" data-testid="daily-waiting">
              Waiting for {waiting.join(', ')}…
            </p>
          )}
        </div>
      </div>
      {unseen > 0 && (
        <Button type="button" size="sm" data-testid="daily-new-pill" onClick={toBottom} className="absolute bottom-3 left-1/2 -translate-x-1/2 shadow-md max-md:h-11">
          <ArrowDownIcon /> New messages
        </Button>
      )}
    </div>
  )
}
