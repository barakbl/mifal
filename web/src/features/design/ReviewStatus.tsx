// The review controls of one demo version (the findings themselves are items on the changes list, ChangesPanel.tsx): the
// Review button, the progress, the round's counts, mifal's own warnings about the demo build, the states with no
// screenshot, and what blocks "Finish design" (only blocking findings do).
import { useAutoFocus } from '@/hooks/use-mobile'
import { useState } from 'react'
import { CheckCircle2Icon, CircleAlertIcon, Loader2Icon, ScanEyeIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { FinishGate, ReviewState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { NOTHING_CHANGED, roundLine } from './pins'

export function MissingShots({
  gate, editable, busy, retaking, asking, asked, paused, onRetake, onAskDesigner, onOverride,
}: {
  gate: FinishGate; editable: boolean; busy: boolean; retaking: boolean; asking: boolean; asked: boolean; paused: boolean
  onRetake: () => void; onAskDesigner: (names: string[]) => void; onOverride: (screen: string, state: string, reason: string | null) => void
}) {
  const autoFocusOk = useAutoFocus()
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
                        className="min-w-0 flex-1 max-md:h-11" data-testid="override-reason" autoFocus={autoFocusOk} onChange={(e) => setReason(e.target.value)}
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

/** "About the demo build, not the design": mifal's own warnings and the states no screenshot reached, with a retake or a fix by the designer. */
export function ReviewWarnings({ warnings, unreachedNames, editable, paused, retaking, asking, asked, onRetake, onAskDesigner }: {
  warnings: string[]; unreachedNames: string[]; editable: boolean; paused: boolean; retaking: boolean; asking: boolean; asked: boolean
  onRetake: () => void; onAskDesigner: (unreached: string[]) => void
}) {
  if (warnings.length === 0 && unreachedNames.length === 0) return null
  return (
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
        <CheckCircle2Icon className="size-4 shrink-0" aria-hidden /> Every screen is approved: the design can be finished.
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

export function ReviewStatus({
  state, loading, error, editable, paused, starting, cost = 0, onReview, onRetake, onAskDesigner, onOverride, overriding = false,
  retaking = false, asking = false, asked = false, waiting = 0, nextVersion = '',
}: {
  state: ReviewState | undefined; loading: boolean; error: string | null
  /** this is the latest version of an open design: it can be reviewed */
  editable: boolean; paused: boolean; starting: boolean
  onReview: () => void; onRetake: () => void; onAskDesigner: (unreached: string[]) => void
  onOverride?: (screen: string, state: string, reason: string | null) => void; overriding?: boolean
  /** the designer was already asked about this review's links: shown until the review is rerun */
  retaking?: boolean; asking?: boolean; asked?: boolean
  /** what the review's reviewer jobs have cost so far (shown while they run) */
  cost?: number
  /** approved changes that wait for Apply, and the version Apply would make: a review of the same version finds nothing new */
  waiting?: number; nextVersion?: string
}) {
  const review = state?.review ?? null
  const running = review?.status === 'running' || state?.shots.status === 'running'
  // only a review blocks another: while the screenshots are being taken a review may start (it waits for them, #1410)
  const reviewing = review?.status === 'running'
  const warnings = review?.warnings ?? []
  const unreached = state?.shots.unreached ?? []
  const unreachedNames = unreached.map((u) => (u.state ? `${u.screen} · ${u.state}` : u.screen))
  const line = review ? roundLine(review) : null
  // a review needs a new version: until Apply makes one, another review would find nothing
  const nothingNew = review?.status === 'done' && review.nothing_changed === true
  const applyFirst = waiting > 0 && review !== null
  return (
    <div data-testid="review-status" className="space-y-3 border-b pb-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="flex items-center gap-2 text-xs font-medium text-muted-foreground"><ScanEyeIcon className="size-3.5" aria-hidden /> UI and UX review</p>
        <Button
          size="sm" className="ml-auto max-md:h-11" data-testid="start-review" disabled={!editable || reviewing || starting || paused || nothingNew || applyFirst} onClick={onReview}
        >
          <ScanEyeIcon /> {review ? 'Review again' : 'Review'}
        </Button>
      </div>
      {error && <p role="alert" className="text-sm text-status-fail-text">{error}</p>}
      {!editable && <p className="text-xs text-muted-foreground" data-testid="review-not-latest">Only the latest version of an open design can be reviewed.</p>}
      {paused && editable && <p className="text-xs text-status-fail-text">The run budget is used up. Raise it to review.</p>}
      {editable && waiting > 0 && (
        <p data-testid="review-waiting" className="text-xs font-medium">
          {waiting} approved {waiting === 1 ? 'change is' : 'changes are'} waiting: apply {waiting === 1 ? 'it' : 'them'} to make {nextVersion || 'the next version'}
        </p>
      )}
      {editable && nothingNew && !running && waiting === 0 && <p data-testid="review-nothing-changed" className="text-xs text-muted-foreground">{NOTHING_CHANGED}</p>}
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
          Two reviewers look at the screenshots, the demo code and the brief. Their findings join the list below as proposed changes you approve, carry to dev or reject. Approve each screen when it is right: later rounds review only what changed. Up to about $3.
        </p>
      ) : review.status === 'failed' ? (
        <p role="alert" data-testid="review-failed" className="flex items-start gap-2 text-sm text-status-fail-text">
          <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> The review did not finish: {review.error || 'a reviewer failed'}
        </p>
      ) : (
        <div className="space-y-3">
          {line && <p data-testid="review-round" className="text-sm font-medium">{line}</p>}
          {Object.entries(review.summaries).filter(([, t]) => t).map(([who, text]) => (
            <p key={who} className="text-xs text-muted-foreground"><span className="font-medium">{who === 'ux' ? 'UX' : 'UI'}:</span> {text}</p>
          ))}
          <ReviewWarnings
            warnings={warnings} unreachedNames={unreachedNames} editable={editable} paused={paused} retaking={retaking} asking={asking} asked={asked}
            onRetake={onRetake} onAskDesigner={onAskDesigner}
          />
        </div>
      )}
      {state && !running && onOverride && (
        <MissingShots
          gate={state.gate} editable={editable} busy={overriding} retaking={retaking} asking={asking} asked={asked} paused={paused}
          onRetake={onRetake} onAskDesigner={onAskDesigner} onOverride={onOverride}
        />
      )}
      {state && !running && <Gate gate={state.gate} />}
    </div>
  )
}
