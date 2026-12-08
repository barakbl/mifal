// The UI/UX review of one demo version: the Review button, the progress, the findings by severity with Accept / Dismiss
// (a one-line reason), and what blocks "Finish design".
import { useState } from 'react'
import { CheckCircle2Icon, CheckIcon, CircleAlertIcon, Loader2Icon, ScanEyeIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { FinishGate, Pin, ReviewState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { SEVERITY_CHIP } from './PinsPanel'
import { groupFindings, SEVERITY_LABEL, SOURCE_LABEL, validReason } from './pins'

function Gate({ gate }: { gate: FinishGate }) {
  return gate.can_finish ? (
    <p data-testid="review-gate-ok" className="flex items-center gap-2 text-sm text-status-ok-text">
      <CheckCircle2Icon className="size-4 shrink-0" aria-hidden /> The review is complete: the design can be finished.
    </p>
  ) : (
    <div data-testid="review-gate-blocked" className="space-y-1 text-sm">
      <p className="font-medium">Not ready to finish</p>
      <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">{gate.blockers.map((b) => <li key={b}>{b}</li>)}</ul>
    </div>
  )
}

function Finding({ pin, editable, busy, onAccept, onDismiss }: {
  pin: Pin; editable: boolean; busy: boolean; onAccept: () => void; onDismiss: (reason: string) => void
}) {
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const ok = validReason(reason)
  const submit = () => { if (ok) { onDismiss(reason.trim()); setAsking(false); setReason('') } }
  return (
    <li data-testid={`finding-${pin.id}`} className={cn('space-y-2 rounded-lg border p-3 text-sm', pin.status === 'dismissed' && 'opacity-70')}>
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <span className="font-medium text-muted-foreground">{pin.source ? SOURCE_LABEL[pin.source] : ''}</span>
        {pin.severity && <span className={cn('rounded-full px-2 py-0.5 font-medium', SEVERITY_CHIP[pin.severity])}>{SEVERITY_LABEL[pin.severity]}</span>}
        {pin.status !== 'proposed' && (
          <span data-testid={`finding-status-${pin.id}`} className="ml-auto rounded-full bg-muted px-2 py-0.5 font-medium text-muted-foreground">
            {pin.status === 'open' ? 'Accepted' : pin.status === 'dismissed' ? 'Dismissed' : pin.status === 'applied' ? 'Applied' : pin.status === 'lost' ? 'Replaced' : 'Resolved'}
          </span>
        )}
      </div>
      <p className="break-words">{pin.text}</p>
      {pin.fix && <p className="break-words text-xs text-muted-foreground"><span className="font-medium">Suggested fix:</span> {pin.fix}</p>}
      {pin.status === 'dismissed' && pin.reason && <p className="text-xs text-muted-foreground" data-testid={`finding-reason-${pin.id}`}>Why: {pin.reason}</p>}
      {editable && pin.status === 'proposed' && (asking ? (
        <div className="space-y-2">
          <label htmlFor={`why-${pin.id}`} className="text-xs font-medium">Why dismiss it? One line: it goes into the brief.</label>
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
          <Button variant="outline" size="sm" className="max-md:h-11 max-md:flex-1" data-testid={`dismiss-${pin.id}`} disabled={busy} onClick={() => setAsking(true)}><XIcon /> Dismiss</Button>
        </div>
      ))}
    </li>
  )
}

export function ReviewPanel({ state, loading, error, editable, paused, starting, deciding, cost = 0, onReview, onAccept, onDismiss }: {
  state: ReviewState | undefined; loading: boolean; error: string | null
  /** this is the latest version of an open design: it can be reviewed and its findings decided */
  editable: boolean; paused: boolean; starting: boolean; deciding: boolean
  /** what the review's reviewer jobs have cost so far (shown while they run) */
  cost?: number
  onReview: () => void; onAccept: (pin: Pin) => void; onDismiss: (pin: Pin, reason: string) => void
}) {
  const review = state?.review ?? null
  const running = review?.status === 'running' || state?.shots.status === 'running'
  const groups = groupFindings(state?.findings ?? [])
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
          Two reviewers look at the screenshots, the demo code and the brief. Their findings become pins you accept or dismiss. Up to about $3.
        </p>
      ) : review.status === 'failed' ? (
        <p role="alert" data-testid="review-failed" className="flex items-start gap-2 text-sm text-status-fail-text">
          <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> The review did not finish: {review.error || 'a reviewer failed'}
        </p>
      ) : (
        <div className="space-y-3">
          {Object.entries(review.summaries).filter(([, t]) => t).map(([who, text]) => (
            <p key={who} className="text-xs text-muted-foreground"><span className="font-medium">{who === 'ux' ? 'UX' : 'UI'}:</span> {text}</p>
          ))}
          {groups.length === 0 ? (
            <p data-testid="review-clean" className="text-sm text-muted-foreground">No findings.</p>
          ) : groups.map((g) => (
            <div key={g.severity} className="space-y-2" data-testid={`findings-${g.severity}`}>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{SEVERITY_LABEL[g.severity]} ({g.items.length})</h3>
              <ul className="space-y-2">
                {g.items.map((p) => (
                  <Finding
                    key={p.id} pin={p} editable={editable} busy={deciding} onAccept={() => onAccept(p)} onDismiss={(r) => onDismiss(p, r)}
                  />
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
      {state && !running && <Gate gate={state.gate} />}
    </section>
  )
}
