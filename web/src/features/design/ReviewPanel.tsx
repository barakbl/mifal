// The UI/UX review of one demo version: the Review button, the progress, the findings by severity with Accept / Dismiss
// (a one-line reason) / Carry to dev, bulk decisions, how much of the round repeats the last one, mifal's own warnings
// about the demo build, and what blocks "Finish design" (only blocking findings do).
import { useState } from 'react'
import {
  CheckCircle2Icon, CheckIcon, CircleAlertIcon, CornerDownRightIcon, Loader2Icon, RepeatIcon, ScanEyeIcon, TriangleAlertIcon, XIcon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { BulkDecisionRequest, FinishGate, Pin, ReviewInfo, ReviewState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { SEVERITY_CHIP } from './PinsPanel'
import { groupFindings, SEVERITY_LABEL, SOURCE_LABEL, STATUS_LABEL, validReason } from './pins'

function MissingShots({
  gate, editable, busy, retaking, asking, asked, paused, onRetake, onAskDesigner, onOverride,
}: {
  gate: FinishGate; editable: boolean; busy: boolean; retaking: boolean; asking: boolean; asked: boolean; paused: boolean
  onRetake: () => void; onAskDesigner: (names: string[]) => void; onOverride: (screen: string, state: string, reason: string | null) => void
}) {
  const missing = gate.missing_shots ?? []
  const overrides = Object.entries(gate.overrides ?? {})
  const [open, setOpen] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  if (missing.length === 0 && overrides.length === 0) return null
  const nameOf = (m: { screen: string; state: string }) => (m.state ? `${m.screen} · ${m.state}` : m.screen)
  return (
    <div data-testid="missing-shots" className="space-y-2 rounded-lg border border-status-warn/40 bg-status-warn/10 p-3 text-sm">
      {missing.length > 0 && (
        <>
          <p className="flex items-center gap-2 font-medium"><TriangleAlertIcon className="size-4 shrink-0" aria-hidden /> No screenshot of {missing.length} state{missing.length === 1 ? '' : 's'}</p>
          <ul className="space-y-2">
            {missing.map((m) => {
              const name = nameOf(m)
              return (
                <li key={name} data-testid="missing-shot" className="space-y-1.5 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="min-w-0 flex-1 break-words font-medium">{name}</span>
                    {editable && open !== name && (
                      <Button variant="outline" size="sm" className="max-md:h-11" data-testid="override-open" onClick={() => { setOpen(name); setReason('') }}>Override…</Button>
                    )}
                  </div>
                  {m.why && <p data-testid="missing-shot-why" className="break-words text-muted-foreground">{m.why}</p>}
                  {editable && open === name && (
                    <form
                      className="flex flex-wrap gap-2"
                      onSubmit={(e) => { e.preventDefault(); if (reason.trim()) { onOverride(m.screen, m.state, reason.trim()); setOpen(null) } }}
                    >
                      <Input
                        value={reason} maxLength={200} aria-label={`Why ${name} needs no screenshot`} placeholder="Why no screenshot is needed"
                        className="min-w-0 flex-1 max-md:h-11" data-testid="override-reason" autoFocus onChange={(e) => setReason(e.target.value)}
                      />
                      <Button type="submit" size="sm" className="max-md:h-11" data-testid="override-save" disabled={busy || !reason.trim()}>Override</Button>
                      <Button type="button" variant="ghost" size="sm" className="max-md:h-11" onClick={() => setOpen(null)}>Cancel</Button>
                    </form>
                  )}
                </li>
              )
            })}
          </ul>
          {editable && (
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm" className="max-md:h-11" data-testid="gate-retake" disabled={retaking} onClick={onRetake}>Retake screenshots</Button>
              <Button variant="outline" size="sm" className="max-md:h-11" data-testid="gate-rebuild-links" disabled={asking || asked || paused} onClick={() => onAskDesigner(missing.map(nameOf))}>
                {asked ? 'Asked the designer' : 'Rebuild the links'}
              </Button>
            </div>
          )}
        </>
      )}
      {overrides.length > 0 && (
        <ul className="space-y-1 text-xs text-muted-foreground">
          {overrides.map(([name, why]) => (
            <li key={name} data-testid="shot-override" className="flex flex-wrap items-center gap-2">
              <span className="min-w-0 flex-1 break-words">{name}: no screenshot: {why}</span>
              {editable && (
                <Button variant="ghost" size="sm" className="max-md:h-11" data-testid="override-undo" disabled={busy} onClick={() => {
                  const [screen, state = ''] = name.split(' · ')
                  onOverride(screen, state, null)
                }}>Undo</Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Gate({ gate }: { gate: FinishGate }) {
  const carried = gate.carried ?? 0
  const note = carried > 0 && (
    <p data-testid="review-gate-carried" className="text-xs text-muted-foreground">
      {carried} non-blocking finding{carried === 1 ? '' : 's'} will be carried into the dev tickets. No decision needed.
    </p>
  )
  return gate.can_finish ? (
    <div className="space-y-1">
      <p data-testid="review-gate-ok" className="flex items-center gap-2 text-sm text-status-ok-text">
        <CheckCircle2Icon className="size-4 shrink-0" aria-hidden /> The review is complete: the design can be finished.
      </p>
      {note}
    </div>
  ) : (
    <div data-testid="review-gate-blocked" className="space-y-1 text-sm">
      <p className="font-medium">Not ready to finish</p>
      <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">{gate.blockers.map((b) => <li key={b}>{b}</li>)}</ul>
      {note}
    </div>
  )
}

/** "Review r5: 20 findings, 12 of them repeat r4's or older findings": the owner sees when the loop is not converging. */
export function convergenceLine(review: ReviewInfo): string | null {
  const findings = review.findings ?? 0
  const repeats = review.repeats ?? 0
  if (review.status !== 'done' || findings === 0) return null
  const head = `Review ${review.id}: ${findings} finding${findings === 1 ? '' : 's'}`
  if (repeats === 0) return review.previous ? `${head}, none of them repeats ${review.previous}'s` : head
  return `${head}, ${repeats} of them repeat ${review.previous ? `${review.previous}'s or older` : 'earlier'} findings`
}

function Finding({ pin, editable, busy, selected, onSelect, onAccept, onDismiss, onDefer }: {
  pin: Pin; editable: boolean; busy: boolean; selected: boolean; onSelect: (on: boolean) => void
  onAccept: () => void; onDismiss: (reason: string) => void; onDefer: () => void
}) {
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const ok = validReason(reason)
  const submit = () => { if (ok) { onDismiss(reason.trim()); setAsking(false); setReason('') } }
  const decidable = editable && pin.status === 'proposed'
  const repeat = pin.repeat_of ? pin.repeat_of.split('/')[0] : null
  return (
    <li data-testid={`finding-${pin.id}`} className={cn('space-y-2 rounded-lg border p-3 text-sm', pin.status === 'dismissed' && 'opacity-70')}>
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        {decidable && (
          <label className="-my-2 flex size-8 cursor-pointer items-center justify-center max-md:-my-3 max-md:size-11">
            <input
              type="checkbox" data-testid={`select-${pin.id}`} aria-label={`Select finding ${pin.id}`} checked={selected} disabled={busy}
              className="size-4 accent-[var(--brand)]" onChange={(e) => onSelect(e.target.checked)}
            />
          </label>
        )}
        <span className="font-medium text-muted-foreground">{pin.source ? SOURCE_LABEL[pin.source] : ''}</span>
        {pin.severity && <span className={cn('rounded-full px-2 py-0.5 font-medium', SEVERITY_CHIP[pin.severity])}>{SEVERITY_LABEL[pin.severity]}</span>}
        {repeat && (
          <span data-testid={`finding-repeat-${pin.id}`} className="flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 font-medium text-muted-foreground">
            <RepeatIcon className="size-3" aria-hidden /> Repeat of {repeat}
          </span>
        )}
        {pin.status !== 'proposed' && (
          <span data-testid={`finding-status-${pin.id}`} className="ml-auto rounded-full bg-muted px-2 py-0.5 font-medium text-muted-foreground">
            {pin.status === 'open' ? 'Accepted' : pin.status === 'lost' ? 'Replaced' : STATUS_LABEL[pin.status]}
          </span>
        )}
      </div>
      <p className="break-words">{pin.text}</p>
      {pin.fix && <p className="break-words text-xs text-muted-foreground"><span className="font-medium">Suggested fix:</span> {pin.fix}</p>}
      {pin.status === 'dismissed' && pin.reason && <p className="text-xs text-muted-foreground" data-testid={`finding-reason-${pin.id}`}>Why: {pin.reason}</p>}
      {decidable && (asking ? (
        <div className="space-y-2">
          <label htmlFor={`why-${pin.id}`} className="text-xs font-medium">Why dismiss it? One line: it goes into the brief, and the dev reviewers will not raise it.</label>
          <Input
            id={`why-${pin.id}`} data-testid={`dismiss-reason-${pin.id}`} autoFocus value={reason} maxLength={200} className="max-md:h-11"
            onChange={(e) => setReason(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') submit() }}
          />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" className="max-md:h-11" onClick={() => { setAsking(false); setReason('') }}>Cancel</Button>
            <Button size="sm" className="max-md:h-11" data-testid={`dismiss-confirm-${pin.id}`} disabled={!ok || busy} onClick={submit}>Dismiss</Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`accept-${pin.id}`} disabled={busy} onClick={onAccept}><CheckIcon /> Accept</Button>
          <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`defer-${pin.id}`} disabled={busy} onClick={onDefer}><CornerDownRightIcon /> Carry to dev</Button>
          <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`dismiss-${pin.id}`} disabled={busy} onClick={() => setAsking(true)}><XIcon /> Dismiss</Button>
        </div>
      ))}
    </li>
  )
}

/** The bar for the selected findings: one request for all of them. */
function BulkBar({ count, busy, onClear, onBulk }: {
  count: number; busy: boolean; onClear: () => void; onBulk: (action: BulkDecisionRequest['action'], reason?: string) => void
}) {
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const ok = validReason(reason)
  const submit = () => { if (ok) { onBulk('dismiss', reason.trim()); setAsking(false); setReason('') } }
  return (
    <div data-testid="bulk-bar" className="sticky bottom-2 z-10 space-y-2 rounded-xl border bg-card p-3 shadow-md">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span data-testid="bulk-count" className="font-medium">{count} selected</span>
        <Button variant="ghost" size="sm" className="max-md:h-11" onClick={onClear}>Clear</Button>
      </div>
      {asking ? (
        <div className="space-y-2">
          <label htmlFor="bulk-why" className="text-xs font-medium">One reason for all {count}: it goes into the brief, and the dev reviewers will not raise them.</label>
          <Input
            id="bulk-why" data-testid="bulk-reason" autoFocus value={reason} maxLength={200} className="max-md:h-11"
            onChange={(e) => setReason(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') submit() }}
          />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" className="max-md:h-11" onClick={() => { setAsking(false); setReason('') }}>Cancel</Button>
            <Button size="sm" className="max-md:h-11" data-testid="bulk-dismiss-confirm" disabled={!ok || busy} onClick={submit}>Dismiss {count}</Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" className="max-md:h-11" data-testid="bulk-accept" disabled={busy} onClick={() => onBulk('accept')}><CheckIcon /> Accept</Button>
          <Button variant="outline" size="sm" className="max-md:h-11" data-testid="bulk-defer" disabled={busy} onClick={() => onBulk('defer')}><CornerDownRightIcon /> Carry to dev</Button>
          <Button variant="outline" size="sm" className="max-md:h-11" data-testid="bulk-dismiss" disabled={busy} onClick={() => setAsking(true)}><XIcon /> Dismiss with one reason</Button>
        </div>
      )}
    </div>
  )
}

export function ReviewPanel({
  state, loading, error, editable, paused, starting, deciding, cost = 0, onReview, onAccept, onDismiss, onDefer, onBulk, onRetake, onAskDesigner, onOverride, overriding = false,
  retaking = false, asking = false, asked = false,
}: {
  state: ReviewState | undefined; loading: boolean; error: string | null
  /** this is the latest version of an open design: it can be reviewed and its findings decided */
  editable: boolean; paused: boolean; starting: boolean; deciding: boolean
  onReview: () => void; onAccept: (pin: Pin) => void; onDismiss: (pin: Pin, reason: string) => void; onDefer: (pin: Pin) => void
  onBulk: (body: BulkDecisionRequest) => void; onRetake: () => void; onAskDesigner: (unreached: string[]) => void
  onOverride?: (screen: string, state: string, reason: string | null) => void; overriding?: boolean
  /** the designer was already asked about this review's links: shown until the review is rerun */
  retaking?: boolean; asking?: boolean; asked?: boolean
  /** what the review's reviewer jobs have cost so far (shown while they run) */
  cost?: number
}) {
  const review = state?.review ?? null
  const running = review?.status === 'running' || state?.shots.status === 'running'
  const groups = groupFindings(state?.findings ?? [])
  const undecided = (state?.findings ?? []).filter((f) => f.status === 'proposed')
  const [picked, setPicked] = useState<string[]>([])
  // only findings that are still undecided can stay selected (a refetch may have decided some)
  const selected = picked.filter((id) => undecided.some((f) => f.id === id))
  const toggle = (id: string, on: boolean) => setPicked(on ? [...selected, id] : selected.filter((x) => x !== id))
  const bulk = (action: BulkDecisionRequest['action'], reason?: string) => {
    onBulk({ action, pin_ids: selected, ...(reason ? { reason } : {}) })
    setPicked([])
  }
  const warnings = review?.warnings ?? []
  const unreached = state?.shots.unreached ?? []
  const unreachedNames = unreached.map((u) => (u.state ? `${u.screen} · ${u.state}` : u.screen))
  const line = review ? convergenceLine(review) : null
  return (
    <section aria-label="Review" data-testid="review-panel" className="space-y-3 rounded-xl border bg-card p-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="flex items-center gap-2 text-sm font-semibold"><ScanEyeIcon className="size-4 text-muted-foreground" aria-hidden /> UI and UX review</h2>
        <Button
          size="sm" className="ml-auto max-md:h-11" data-testid="start-review" disabled={!editable || running || starting || paused} onClick={onReview}
        >
          <ScanEyeIcon /> {review ? 'Review again' : 'Review'}
        </Button>
      </div>
      {error && <p role="alert" className="text-sm text-status-fail-text">{error}</p>}
      {!editable && <p className="text-xs text-muted-foreground" data-testid="review-not-latest">Only the latest version of an open design can be reviewed.</p>}
      {paused && editable && <p className="text-xs text-status-fail-text">The run budget is used up. Raise it to review.</p>}
      {loading && !state ? (
        <div className="h-10 animate-pulse rounded-lg bg-muted/50" aria-busy="true" />
      ) : running ? (
        <div role="status" data-testid="review-running" className="flex items-center gap-2.5 text-sm">
          <Loader2Icon className="size-4 shrink-0 animate-spin text-brand" aria-hidden />
          <span className="min-w-0 flex-1">
            {state?.shots.status === 'running' ? 'Taking screenshots…' : 'The UI and UX reviewers are looking at the screenshots and the demo code…'}
            {cost > 0 && <span data-testid="review-cost" className="text-muted-foreground"> {formatCost(cost)} so far.</span>}
          </span>
        </div>
      ) : review === null ? (
        <p data-testid="review-none" className="text-sm text-muted-foreground">
          Two reviewers look at the screenshots, the demo code and the brief. Their findings become pins you accept, carry to dev or dismiss. Only blocking findings must be decided. Up to about $3.
        </p>
      ) : review.status === 'failed' ? (
        <p role="alert" data-testid="review-failed" className="flex items-start gap-2 text-sm text-status-fail-text">
          <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> The review did not finish: {review.error || 'a reviewer failed'}
        </p>
      ) : (
        <div className="space-y-3">
          {line && (
            <p data-testid="review-convergence" className={cn('text-sm font-medium', (review.repeats ?? 0) > 0 && 'text-status-warn-text')}>{line}</p>
          )}
          {Object.entries(review.summaries).filter(([, t]) => t).map(([who, text]) => (
            <p key={who} className="text-xs text-muted-foreground"><span className="font-medium">{who === 'ux' ? 'UX' : 'UI'}:</span> {text}</p>
          ))}
          {(warnings.length > 0 || unreached.length > 0) && (
            <div data-testid="review-warnings" className="space-y-2 rounded-lg border border-status-warn/40 bg-status-warn/10 p-3 text-sm">
              <p className="flex items-center gap-2 font-medium"><TriangleAlertIcon className="size-4 shrink-0" aria-hidden /> About the demo build, not the design</p>
              <ul className="list-disc space-y-0.5 break-words pl-5 text-xs text-muted-foreground [overflow-wrap:anywhere]">
                {warnings.map((w) => <li key={w}>{w}</li>)}
                {unreachedNames.length > 0 && warnings.every((w) => !unreachedNames.some((n) => w.includes(n))) && (
                  <li>The demo did not show {unreachedNames.join(', ')} from its link.</li>
                )}
              </ul>
              {editable && (
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" size="sm" className="max-md:h-11" data-testid="retake-shots" disabled={retaking} onClick={onRetake}>Retake screenshots</Button>
                  <Button variant="outline" size="sm" className="max-md:h-11" data-testid="ask-designer" disabled={asking || asked || paused} onClick={() => onAskDesigner(unreachedNames)}>
                    {asked ? 'Asked the designer' : 'Ask the designer to fix the links'}
                  </Button>
                </div>
              )}
            </div>
          )}
          {editable && undecided.length > 1 && (
            <label className="flex min-h-9 cursor-pointer items-center gap-2 text-xs font-medium max-md:min-h-11">
              <input
                type="checkbox" data-testid="select-all" className="size-4 accent-[var(--brand)]" disabled={deciding}
                checked={selected.length === undecided.length} onChange={(e) => setPicked(e.target.checked ? undecided.map((f) => f.id) : [])}
              />
              Select all undecided ({undecided.length})
            </label>
          )}
          {groups.length === 0 ? (
            <p data-testid="review-clean" className="text-sm text-muted-foreground">No findings.</p>
          ) : groups.map((g) => (
            <div key={g.severity} className="space-y-2" data-testid={`findings-${g.severity}`}>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{SEVERITY_LABEL[g.severity]} ({g.items.length})</h3>
              <ul className="space-y-2">
                {g.items.map((p) => (
                  <Finding
                    key={p.id} pin={p} editable={editable} busy={deciding} selected={selected.includes(p.id)} onSelect={(on) => toggle(p.id, on)}
                    onAccept={() => onAccept(p)} onDismiss={(r) => onDismiss(p, r)} onDefer={() => onDefer(p)}
                  />
                ))}
              </ul>
            </div>
          ))}
          {editable && selected.length > 0 && <BulkBar count={selected.length} busy={deciding} onClear={() => setPicked([])} onBulk={bulk} />}
        </div>
      )}
      {state && !running && onOverride && (
        <MissingShots
          gate={state.gate} editable={editable} busy={overriding} retaking={retaking} asking={asking} asked={asked} paused={paused}
          onRetake={onRetake} onAskDesigner={onAskDesigner} onOverride={onOverride}
        />
      )}
      {state && !running && <Gate gate={state.gate} />}
    </section>
  )
}
