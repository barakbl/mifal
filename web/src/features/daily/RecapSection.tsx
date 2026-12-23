import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { HistoryIcon } from 'lucide-react'
import type { DailyRecap, RecapFailed, RecapItem, RecapMerged, RecapTicket } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { formatMs, windowLabel } from './format'
import { ChallengerMark } from '@/features/challenger/ChallengerMark'

const proposedOf = (r: DailyRecap) => r.items.filter((i) => i.status === 'proposed')

type Kind = 'merged' | 'failed' | 'closed' | 'new' | 'items'
const KINDS: { id: Kind; label: string; count: (r: DailyRecap) => number }[] = [
  { id: 'merged', label: 'merged', count: (r) => r.counts.merged },
  { id: 'failed', label: 'failed', count: (r) => r.counts.failed },
  { id: 'closed', label: 'closed', count: (r) => r.counts.closed },
  { id: 'new', label: 'new', count: (r) => r.counts.new },
  { id: 'items', label: 'open items', count: (r) => proposedOf(r).length },
]
const HEADING: Record<Kind, string> = {
  merged: 'Merged', failed: 'Failed or cancelled', closed: 'Closed without a merge', new: 'New and triaged', items: 'Last daily’s action items',
}
const linkCls = 'text-primary underline-offset-2 hover:underline max-md:inline-flex max-md:min-h-11 max-md:items-center'

/** "#12" linking to the run (inside mifal) or, failing that, to the ticket on GitHub. */
function TicketRef({ repo, number, url, seq }: { repo: string; number: number | null; url: string | null; seq: number | null }) {
  if (number == null) return <span className="tabular-nums">run {seq}</span>
  const text = `#${number}`
  if (seq != null) return <Link className={cn(linkCls, 'tabular-nums')} to={repoPath(repo, `/runs/${number}/${seq}`)}>{text}</Link>
  if (url) return <a className={cn(linkCls, 'tabular-nums')} href={url} target="_blank" rel="noreferrer">{text}</a>
  return <span className="tabular-nums">{text}</span>
}

function Row({ children, testId }: { children: ReactNode; testId: string }) {
  return <li className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 px-3 py-2 text-sm" data-testid={testId}>{children}</li>
}

function Merged({ repo, m }: { repo: string; m: RecapMerged }) {
  const facts = [m.total_ms ? formatMs(m.total_ms) : null, m.cost_usd ? `$${m.cost_usd.toFixed(2)}` : null, m.longest_phase ? `longest: ${m.longest_phase}` : null].filter(Boolean)
  return (
    <Row testId={`recap-merged-${m.number}`}>
      <TicketRef repo={repo} number={m.number} url={m.url} seq={m.run_seq} />
      <span className="min-w-0 flex-1 break-words">{m.title}</span>
      {facts.length > 0 && <span className="text-xs text-muted-foreground">{facts.join(' · ')}</span>}
    </Row>
  )
}

function Failed({ repo, f }: { repo: string; f: RecapFailed }) {
  return (
    <Row testId={`recap-failed-${f.ticket ?? f.run_seq}`}>
      <TicketRef repo={repo} number={f.ticket} url={f.url} seq={f.run_seq} />
      <span className="min-w-0 flex-1 break-words">{f.title}</span>
      <span className="text-xs text-muted-foreground">{f.status}{f.step ? ` at ${f.step}` : ''}{f.reason ? `: ${f.reason}` : ''}</span>
    </Row>
  )
}

function Ticket({ repo, t, kind }: { repo: string; t: RecapTicket; kind: 'closed' | 'new' }) {
  return (
    <Row testId={`recap-${kind}-${t.number}`}>
      <TicketRef repo={repo} number={t.number} url={t.url} seq={null} />
      <span className="min-w-0 flex-1 break-words">{t.title}</span>
      <span className="text-xs text-muted-foreground">{t.detail}{t.origin ? ` · from ${t.origin}` : ''}</span>
    </Row>
  )
}

const OUTCOME: Record<string, string> = { proposed: 'still proposed', watch: 'watching', dropped: 'dropped', ticket: 'ticket' }

function Item({ repo, i }: { repo: string; i: RecapItem }) {
  return (
    <Row testId={`recap-item-${i.id}`}>
      {i.ticket != null && <TicketRef repo={repo} number={i.ticket} url={i.url} seq={null} />}
      <span className="min-w-0 flex-1 break-words">{i.title}</span>
      <span className="text-xs text-muted-foreground">{OUTCOME[i.status] ?? i.status}{i.ticket_state ? ` · ${i.ticket_state}` : ''}</span>
    </Row>
  )
}

function List({ repo, recap, kind, proposedOnly }: { repo: string; recap: DailyRecap; kind: Kind; proposedOnly?: boolean }) {
  const rows = {
    merged: () => recap.merged.map((m) => <Merged key={m.number} repo={repo} m={m} />),
    failed: () => recap.failed.map((f) => <Failed key={`${f.ticket}-${f.run_seq}`} repo={repo} f={f} />),
    closed: () => recap.closed.map((t) => <Ticket key={t.number} repo={repo} t={t} kind="closed" />),
    new: () => recap.new.map((t) => <Ticket key={t.number} repo={repo} t={t} kind="new" />),
    items: () => (proposedOnly ? proposedOf(recap) : recap.items).map((i) => <Item key={i.id} repo={repo} i={i} />),
  }[kind]()
  return (
    <ul
      className="max-h-80 divide-y overflow-y-auto rounded-xl border bg-card outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      tabIndex={0} aria-label={HEADING[kind]} data-testid={`recap-list-${kind}`}
    >
      {rows}
    </ul>
  )
}

/** The brain line of the recap: "Brain: 3 failures a note warns about, 2 with the note missing; 1 note flagged." Nothing when there were none. */
export function brainLine(recap: DailyRecap): string | null {
  const b = recap.brain
  if (!b || (b.warned === 0 && b.flagged === 0)) return null
  const parts = []
  if (b.warned > 0) parts.push(`${b.warned} ${b.warned === 1 ? 'failure' : 'failures'} a note warns about, ${b.missed} with the note missing`)
  if (b.flagged > 0) parts.push(`${b.flagged} ${b.flagged === 1 ? 'note' : 'notes'} flagged`)
  return `Brain: ${parts.join('; ')}.`
}

/** The Challenger's line of the recap: "Challenger: 2 new, 1 proven and waiting for you, retired 1 note, $6.40 of $25 used". Nothing (no empty slot) when it raised, proved and retired nothing; spend alone is none. Same words as `RecapChallenger.line()` on the server. */
export function challengerLine(recap: DailyRecap): string | null {
  const c = recap.challenger
  if (!c || (c.new === 0 && c.proven === 0 && c.retired === 0)) return null
  const parts: string[] = []
  if (c.new) parts.push(`${c.new} new`)
  if (c.proven) parts.push(`${c.proven} proven and waiting for you`)
  if (c.retired) parts.push(`retired ${c.retired} ${c.retired === 1 ? 'note' : 'notes'}`)
  if (c.cap_usd > 0) parts.push(`$${c.spent_usd.toFixed(2)} of $${Number.isInteger(c.cap_usd) ? c.cap_usd.toFixed(0) : c.cap_usd.toFixed(2)} used`)
  return `Challenger: ${parts.join(', ')}`
}

function ChallengerRecapLine({ recap }: { recap: DailyRecap }) {
  const text = challengerLine(recap)
  return text ? (
    <p className="mb-1 flex items-start gap-1.5 text-sm" data-testid="recap-challenger">
      <ChallengerMark className="mt-0.5 size-3.5 shrink-0 text-brand" aria-hidden />
      <span className="min-w-0 break-words">{text}</span>
    </p>
  ) : null
}

function BrainLine({ recap }: { recap: DailyRecap }) {
  const text = brainLine(recap)
  return text ? <p className="mt-1 text-sm text-muted-foreground" data-testid="recap-brain">{text}</p> : null
}

/** The start panel's line: "Since Tue 09:12: 4 merged · 1 failed …", each count opens its tickets. */
export function RecapLine({ repo, recap }: { repo: string; recap: DailyRecap }) {
  const [open, setOpen] = useState<Kind | null>(null)
  const shown = KINDS.filter((k) => k.count(recap) > 0)
  return (
    <section className="mt-8" aria-labelledby="daily-since" data-testid="daily-recap">
      <h2 id="daily-since" className="mb-2 text-sm font-medium">Since last daily</h2>
      <ChallengerRecapLine recap={recap} />
      <p className="flex flex-wrap items-center gap-x-1 text-sm text-muted-foreground" data-testid="daily-recap-line">
        <HistoryIcon className="mr-1 size-3.5" aria-hidden />
        {shown.length === 0
          ? <span>{recap.capped ? 'Nothing happened in the last 7 days' : `Nothing happened ${windowLabel(recap.since, false).replace(/^Since/, 'since')}`}</span>
          : <span>{windowLabel(recap.since, recap.capped)}:</span>}
        {shown.map((k, n) => (
          <span key={k.id} className="inline-flex items-center gap-1">
            <button
              type="button" aria-expanded={open === k.id} aria-controls="daily-recap-open" data-testid={`recap-count-${k.id}`}
              onClick={() => setOpen(open === k.id ? null : k.id)}
              className={cn('rounded px-1 text-foreground underline-offset-2 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 ', open === k.id && 'bg-muted')}
            >
              {k.count(recap)} {k.label}
            </button>
            {/* the separator belongs to the item before it, so a wrapped line never starts with "·" */}
            {n < shown.length - 1 && <span aria-hidden>·</span>}
          </span>
        ))}
      </p>
      <BrainLine recap={recap} />
      {open && <div id="daily-recap-open" className="mt-2"><List repo={repo} recap={recap} kind={open} proposedOnly /></div>}
    </section>
  )
}

/** The result screen's section, above the summary: the window and every list. Renders nothing for a daily without a recap. */
export function RecapSection({ repo, recap }: { repo: string; recap: DailyRecap | null }) {
  if (!recap) return null
  const kinds = KINDS.filter((k) => (k.id === 'items' ? recap.items.length : k.count(recap)) > 0)
  return (
    <section className="mb-6" aria-labelledby="daily-recap-title" data-testid="daily-recap-section">
      <h3 id="daily-recap-title" className="text-sm font-semibold">Since last daily</h3>
      <p className="mb-2 text-xs text-muted-foreground" data-testid="daily-recap-window">{windowLabel(recap.since, recap.capped)}</p>
      <ChallengerRecapLine recap={recap} />
      {kinds.length === 0 && <p className="text-sm text-muted-foreground">Nothing happened in this window.</p>}
      <BrainLine recap={recap} />
      {kinds.map((k) => (
        <div key={k.id} className="mb-3">
          <h4 className="mb-1 text-xs font-medium text-muted-foreground">{HEADING[k.id]} · {k.id === 'items' ? recap.items.length : k.count(recap)}</h4>
          <List repo={repo} recap={recap} kind={k.id} />
        </div>
      ))}
    </section>
  )
}
