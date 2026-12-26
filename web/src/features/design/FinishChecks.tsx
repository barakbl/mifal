// #1416, #1503: what stands between the list and Finish. The first line says how many things need the person ("3 things need
// you before Finish", "Nothing needs you") and only those are listed, each with a button that does the fix in place. Warnings
// (none stops Finish) and notes (equal ones grouped) are folded behind a count. With nothing to fix it says "Ready to create 7 tickets".
import type { ReactNode } from 'react'
import { CheckCircle2Icon, CircleAlertIcon, Loader2Icon, RefreshCwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { Restated, SplitBlocker, SplitDraft } from '@/lib/api/types'
import { Fold } from './Fold'
import { groupNotes } from './groupNotes'
import { RestatedCriteria } from './RestatedCriteria'
import type { NotKept } from './splitMerge'

const selectClass = 'h-8 max-w-full rounded-lg border bg-background px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11'
const buttonClass = 'max-md:h-11'

/** The body with the reference `[R7]` taken out of the criterion that names it (the rest of the criterion stays). */
export function dropReference(body: string, criterion: string, rid: string): string {
  const cleaned = criterion.replace(new RegExp(`\\s*\\[${rid}\\](?:,)?`, 'g'), '').replace(/,\s+(and|or)\b/g, ' $1').replace(/\s{2,}/g, ' ').replace(/\s+([,.;])/g, '$1').trim()
  return body.split('\n').map((ln) => (ln.trim() === `- ${criterion}` ? `${ln.slice(0, ln.indexOf('-'))}- ${cleaned}` : ln)).join('\n')
}

export interface ChecksProps {
  tickets: SplitDraft[]
  blockers: SplitBlocker[]
  restated: Restated[]
  warnings: string[]
  notes: string[]
  /** 1-based numbers of the tickets with no title */
  untitled: number[]
  /** the list is out of date (the design changed after it was made) */
  stale: boolean
  /** the answer of the check is for an older list, or on its way */
  checking: boolean
  /** the check could not run: Finish still checks by itself */
  failed: boolean
  layoutReasons: Record<string, string>
  busy: boolean
  retaking: boolean
  onReason: (screen: string, text: string) => void
  /** give a requirement to a ticket (`''`: to none) */
  onGive: (rid: string, key: string) => void
  onWire: (fid: string, key: string) => void
  onDropRef: (ticket: string, criterion: string, rid: string) => void
  onEdit: (key: string, field: 'body' | 'title') => void
  onRetake: () => void
  onAgain: () => void
  onDropRestated: (r: Restated) => void
  onReopenRestated: (r: Restated) => void
}

interface Row { id: string; message: string; fix: ReactNode; /** false: the owner gave a reason, so it no longer counts (the row stays, to read or edit the reason) */ open: boolean }

const hasReason = (reasons: Record<string, string>, screen: string) => (reasons[screen] ?? '').trim() !== ''

/** How many things stand between the list and Finish, counted once for the heading and the footer: a screen's facts problems are one
 * row (one reason answers all of them), and a facts problem whose screen has a reason is settled. */
export function mustFixCount(p: { blockers: SplitBlocker[]; untitled: number[]; restated: Restated[]; layoutReasons: Record<string, string> }): number {
  const open = p.blockers.filter((b) => b.kind !== 'restated' && !(b.kind === 'facts' && hasReason(p.layoutReasons, b.screen)))
  const factScreens = new Set(open.filter((b) => b.kind === 'facts').map((b) => b.screen))
  return p.untitled.length + open.filter((b) => b.kind !== 'facts').length + factScreens.size + p.restated.length
}

const ticketName = (tickets: SplitDraft[], key: string) => {
  const i = tickets.findIndex((t) => t.key === key)
  return i < 0 ? key : `#${i + 1} ${tickets[i].title || 'Untitled'}`
}

function TicketSelect({ tickets, label, testId, none, onPick }: {
  tickets: SplitDraft[]; label: string; testId: string; none?: boolean; onPick: (key: string) => void
}) {
  return (
    <select aria-label={label} data-testid={testId} value="" className={selectClass} onChange={(e) => { if (e.target.value !== '') onPick(e.target.value === '\u0000' ? '' : e.target.value) }}>
      <option value="">Give to…</option>
      {none && <option value={'\u0000'}>No ticket</option>}
      {tickets.map((t, i) => <option key={t.key} value={t.key}>#{i + 1} {t.title || 'Untitled'}</option>)}
    </select>
  )
}

function rowsOf(p: ChecksProps): Row[] {
  const { tickets } = p
  const rows: Row[] = []
  p.untitled.forEach((n) => rows.push({
    id: `title-${n}`, message: `Ticket ${n} has no title.`,
    fix: <Button size="sm" variant="outline" className={buttonClass} data-testid={`fix-title-${n}`} onClick={() => p.onEdit(tickets[n - 1].key, 'title')}>Edit ticket</Button>, open: true,
  }))
  const facts = p.blockers.filter((b) => b.kind === 'facts')
  const shownScreens = new Set<string>()
  p.blockers.forEach((b, i) => {
    if (b.kind === 'restated') return // listed with its two buttons below
    const id = `${b.kind}-${b.requirement || b.flow || b.ticket || b.screen}-${i}`
    const open = true
    const give = (rid: string) => (
      <>
        {b.suggest && (
          <Button size="sm" variant="outline" className={buttonClass} data-testid={`fix-give-${rid}`} onClick={() => p.onGive(rid, b.suggest)}>
            Give to {ticketName(tickets, b.suggest)}
          </Button>
        )}
        <TicketSelect tickets={tickets} label={`Give [${rid}] to`} testId={`fix-pick-${rid}`} none={b.message.includes('about the split itself')} onPick={(k) => p.onGive(rid, k)} />
      </>
    )
    if (b.kind === 'owner' || b.kind === 'scope') rows.push({ id, message: b.message, fix: give(b.requirement), open })
    else if (b.kind === 'criteria') {
      rows.push({
        id, message: b.message, open,
        fix: (
          <>
            {give(b.requirement)}
            <Button size="sm" variant="outline" className={buttonClass} data-testid={`fix-drop-ref-${b.requirement}`} onClick={() => p.onDropRef(b.ticket, b.criterion, b.requirement)}>
              Drop from the criterion
            </Button>
          </>
        ),
      })
    } else if (b.kind === 'flow') {
      rows.push({
        id, message: b.message, open,
        fix: (
          <>
            {b.suggest && (
              <Button size="sm" variant="outline" className={buttonClass} data-testid={`fix-wire-${b.flow}`} onClick={() => p.onWire(b.flow, b.suggest)}>
                Give to {ticketName(tickets, b.suggest)}
              </Button>
            )}
            <TicketSelect tickets={tickets} label={`Ticket that wires ${b.flow}`} testId={`fix-wire-pick-${b.flow}`} onPick={(k) => p.onWire(b.flow, k)} />
          </>
        ),
      })
    } else if (b.kind === 'facts') {
      if (shownScreens.has(b.screen)) return
      shownScreens.add(b.screen)
      const mine = facts.filter((f) => f.screen === b.screen)
      rows.push({
        id: `facts-${b.screen}`, message: mine.map((f) => f.message).join(' · '), open: !hasReason(p.layoutReasons, b.screen),
        fix: (
          <Input
            aria-label={`Reason the Layout of ${b.screen} differs`} data-testid={`layout-reason-${b.screen}`} placeholder="Why it differs, or fix the Layout text"
            value={p.layoutReasons[b.screen] ?? ''} maxLength={300} onChange={(e) => p.onReason(b.screen, e.target.value)} className="max-md:h-11"
          />
        ),
      })
    } else if (b.kind === 'screenshots') {
      rows.push({
        id, message: b.message, open,
        fix: (
          <Button size="sm" variant="outline" className={buttonClass} disabled={p.retaking} data-testid="fix-retake" onClick={p.onRetake}>
            {p.retaking ? 'Taking the screenshots…' : 'Retake screenshots'}
          </Button>
        ),
      })
    } else { // split, state, layout: the text of a ticket is wrong
      const key = b.ticket || tickets[0]?.key || ''
      rows.push({
        id, message: b.message, open,
        fix: key
          ? <Button size="sm" variant="outline" className={buttonClass} data-testid={`fix-edit-${key}-${i}`} onClick={() => p.onEdit(key, 'body')}>Edit ticket</Button>
          : null,
      })
    }
  })
  return rows
}

/** What of the person's edits the new list does not hold, with "Use my text" for an edited body. */
export function MergeNotice({ items, onUseText, onDismiss }: { items: NotKept[]; onUseText: (n: NotKept) => void; onDismiss: () => void }) {
  if (items.length === 0) return null
  return (
    <div role="status" data-testid="split-merge-notice" className="space-y-2 rounded-lg bg-status-warn/10 p-2.5 text-sm text-status-warn-text">
      <p className="font-medium">The new list keeps your titles, workflow, “start now” and added tickets. Not kept:</p>
      <ul className="space-y-1.5">
        {items.map((n) => (
          <li key={n.id} data-testid={`not-kept-${n.id}`} className="flex flex-wrap items-center gap-2">
            <span className="min-w-0 flex-1 break-words">{n.text}</span>
            {n.body !== undefined && (
              <Button size="sm" variant="outline" className={buttonClass} data-testid={`use-my-text-${n.ticket}`} onClick={() => onUseText(n)}>Use my text</Button>
            )}
          </li>
        ))}
      </ul>
      <Button size="sm" variant="ghost" className={buttonClass} data-testid="split-merge-dismiss" onClick={onDismiss}>Got it</Button>
    </div>
  )
}

export function FinishChecks(p: ChecksProps) {
  const rows = rowsOf(p)
  const must = mustFixCount(p)
  const staleBanner = p.stale && (
    <div role="alert" data-testid="split-stale" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-warn-text/40 bg-status-warn/10 p-3 text-sm text-status-warn-text">
      <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1 break-words"><span className="font-medium">The design changed after this list was made.</span> A finding was carried or decided, or the brief changed. Finish waits until the list is made again.</span>
      <Button size="sm" className={buttonClass} disabled={p.busy} data-testid="split-stale-again" onClick={p.onAgain}><RefreshCwIcon /> Make the list again</Button>
    </div>
  )
  return (
    <section aria-label="Checks before Finish" data-testid="finish-checks" className="space-y-2.5">
      {staleBanner}
      {must > 0 || rows.length > 0 || p.restated.length > 0 ? (
        <div data-testid="finish-must-fix" className="space-y-2 rounded-xl border border-status-fail-text/30 p-3">
          {must > 0
            ? <h3 data-testid="finish-needs-you" className="text-sm font-medium text-status-fail-text">{must} thing{must === 1 ? '' : 's'} need{must === 1 ? 's' : ''} you before Finish</h3>
            : <h3 className="text-sm font-medium">Layout differences with a reason</h3>}
          {rows.length > 0 && <ul className="space-y-2">
            {rows.map((r) => (
              <li key={r.id} data-testid={`must-fix-${r.id}`} data-open={r.open} className="space-y-1.5 rounded-lg bg-muted/30 p-2.5 text-sm">
                <p className="break-words">{r.message}</p>
                {r.fix && <div className="flex flex-wrap items-center gap-2">{r.fix}</div>}
              </li>
            ))}
          </ul>}
          <RestatedCriteria items={p.restated} busy={p.busy} onDrop={p.onDropRestated} onReopen={p.onReopenRestated} />
        </div>
      ) : null}
      {must > 0 || p.stale ? null : p.checking ? (
        <p role="status" data-testid="finish-checking" className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2Icon className="size-4 animate-spin" aria-hidden />Checking the list…</p>
      ) : p.failed ? (
        <p role="status" data-testid="finish-check-failed" className="text-sm text-muted-foreground">The list could not be checked here. Finish checks it again.</p>
      ) : (
        <div role="status" className="space-y-0.5">
          <p data-testid="finish-needs-you" className="text-sm font-medium">Nothing needs you</p>
          <p data-testid="finish-ready" className="flex items-center gap-2 text-sm font-medium text-status-ok-text">
            <CheckCircle2Icon className="size-4 shrink-0" aria-hidden />Ready to create {p.tickets.length} ticket{p.tickets.length === 1 ? '' : 's'}
          </p>
        </div>
      )}
      {p.warnings.length > 0 && (
        <Fold testId="finish-please-check" tone="warn" summary={`${p.warnings.length} to look at, none stops Finish`}>
          <ul className="list-disc space-y-0.5 pl-5">{p.warnings.map((w, i) => <li key={`${i}-${w}`} className="break-words">{w}</li>)}</ul>
        </Fold>
      )}
      {p.notes.length > 0 && (
        <Fold testId="finish-notes" summary={`Notes (${p.notes.length})`} className="text-muted-foreground">
          <ul className="list-disc space-y-0.5 pl-5">
            {groupNotes(p.notes).map((g, i) => (
              <li key={`${i}-${g.key}`} className="break-words">
                {g.items.length === 1 ? g.text : (
                  <details data-testid="finish-note-group">
                    <summary className="cursor-pointer max-md:min-h-11 max-md:py-2 pointer-coarse:min-h-11">{g.text}</summary>
                    <ul className="mt-1 list-disc space-y-0.5 pl-5">{g.items.map((n, j) => <li key={`${j}-${n}`} className="break-words">{n}</li>)}</ul>
                  </details>
                )}
              </li>
            ))}
          </ul>
        </Fold>
      )}
    </section>
  )
}
