// The tickets of the umbrella: state, estimate and real cost (#1535). "Set aside" is a state of its own.
import { Link } from 'react-router'
import { BanIcon, CheckIcon, CircleDashedIcon, LoaderCircleIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import type { ResultTicket } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { ticketLook, usd, type TicketLook } from './lib'

const TONE: Record<TicketLook['tone'], string> = {
  ok: 'text-status-ok-text',
  active: 'text-status-active-text',
  warn: 'text-status-warn-text',
  fail: 'text-status-fail-text',
  idle: 'text-muted-foreground',
  aside: 'text-muted-foreground italic',
}

function Icon({ tone }: { tone: TicketLook['tone'] }) {
  const c = 'size-3.5 shrink-0'
  if (tone === 'ok') return <CheckIcon className={c} aria-hidden />
  if (tone === 'active') return <LoaderCircleIcon className={`${c} animate-spin motion-reduce:animate-none`} aria-hidden />
  if (tone === 'fail') return <XIcon className={c} aria-hidden />
  if (tone === 'warn') return <TriangleAlertIcon className={c} aria-hidden />
  if (tone === 'aside') return <BanIcon className={c} aria-hidden />
  return <CircleDashedIcon className={c} aria-hidden />
}

export function Tickets({ tickets }: { tickets: ResultTicket[] }) {
  const repo = useRepoId()
  if (tickets.length === 0) return null
  return (
    <section aria-labelledby="umbrella-tickets-h" className="space-y-2" data-testid="umbrella-tickets">
      <h2 id="umbrella-tickets-h" className="text-sm font-semibold">Tickets <span className="font-normal text-muted-foreground">{tickets.length}</span></h2>
      <ul className="divide-y rounded-lg border bg-card">
        {tickets.map((t) => {
          const look = ticketLook(t)
          return (
            <li key={t.number} data-testid="umbrella-ticket" data-state={t.state} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm">
              <span className="min-w-0 flex-1 basis-48 break-words">
                {t.run_seq != null ? (
                  <Link to={repoPath(repo, `/runs/${t.number}/${t.run_seq}`)} className="font-medium underline-offset-2 hover:underline focus-visible:underline">#{t.number}</Link>
                ) : <span className="font-medium">#{t.number}</span>}{' '}
                <span className={t.state === 'set_aside' ? 'text-muted-foreground' : ''}>{t.title}</span>
              </span>
              <span className={`inline-flex items-center gap-1 text-xs font-medium ${TONE[look.tone]}`} data-testid="ticket-state"><Icon tone={look.tone} />{look.label}</span>
              <span className="font-mono text-xs text-muted-foreground tabular-nums" data-testid="ticket-money">
                {t.estimate_usd > 0 ? `est. ${usd(t.estimate_usd)}` : 'no estimate'} · {usd(t.spent_usd)} spent
              </span>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
