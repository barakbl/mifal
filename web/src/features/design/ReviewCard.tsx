// The Review card of the Refine step (#948): the "Auto review" switch (a review runs after each Apply; Finish never needs
// one), what the last review found, and a badge per screen (reviewed, changed since the last review, clean). The findings
// themselves are items on the changes list. One review by hand stays available as the second action.
import { CheckCircle2Icon, CircleAlertIcon, EyeIcon, InfoIcon, Loader2Icon, ScanEyeIcon } from 'lucide-react'
import { Hint } from '@/components/hint'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import type { ReviewState, ScreenStatus } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { ReviewBadge } from './ReviewBadge'
import { roundLine } from './pins'
import { MissingShots, ReviewWarnings } from './ReviewStatus'
import { RulesLine } from './RulesLine'

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

function ScreenRows({ screens, auto }: { screens: ScreenStatus[]; auto: boolean }) {
  const reviewed = screens.filter((s) => s.review)
  if (reviewed.length === 0) return null
  const changed = reviewed.filter((s) => s.review === 'changed').length
  const line = (s: ScreenStatus) => s.review === 'changed' ? `Changed after the review in ${s.reviewed_in}`
    : s.review === 'clean' ? `Clean in ${s.reviewed_in}` : `Reviewed in ${s.reviewed_in}`
  return (
    <div data-testid="review-screens" className="space-y-2">
      <ul className="divide-y rounded-lg border">
        {reviewed.map((s) => (
          <li key={s.screen} data-testid="review-screen-row" className="flex flex-wrap items-center gap-x-2 gap-y-1 px-2.5 py-2 text-sm">
            <span className="min-w-0 flex-1">
              <span className="block break-words font-medium [overflow-wrap:anywhere]">{s.screen}</span>
              <span className="block text-xs text-muted-foreground">{line(s)}</span>
            </span>
            <ReviewBadge review={s.review} />
          </li>
        ))}
      </ul>
      {changed > 0 && (
        <p data-testid="review-changed-note" className="text-xs text-muted-foreground">
          {plural(changed, 'screen changed', 'screens changed')} since the review: {auto ? 'it is reviewed again after the next Apply.' : 'review again to look at it.'}
        </p>
      )}
    </div>
  )
}

export function ReviewCard({
  state, loading, error, version, nextVersion, editable, paused, starting, toggling, waiting, cost, screens, onToggle, onReview, onApprove,
  retaking, asking, asked, overriding, onRetake, onAskDesigner, onOverride,
}: {
  state: ReviewState | undefined; loading: boolean; error: string | null
  /** the version shown, and the one the next Apply makes */
  version: string; nextVersion: string
  editable: boolean; paused: boolean; starting: boolean; toggling: boolean
  /** approved changes that wait for Apply: a review of the same version finds nothing new */
  waiting: number
  /** what the reviewer jobs cost so far */
  cost: number
  screens: ScreenStatus[]
  onToggle: (on: boolean) => void; onReview: () => void; onApprove: () => void
  retaking: boolean; asking: boolean; asked: boolean; overriding: boolean
  onRetake: () => void; onAskDesigner: (names: string[]) => void; onOverride: (screen: string, state: string, reason: string | null) => void
}) {
  const auto = state?.auto ?? true
  const review = state?.review ?? null
  const shotsRunning = state?.shots.status === 'running'
  const running = review?.status === 'running' || shotsRunning
  const open = (state?.findings ?? []).filter((p) => p.status === 'proposed' || p.status === 'approved')
  const worth = open.filter((p) => p.severity !== 'nice_to_have').length
  const notes = open.length - worth
  const nothingNew = review?.status === 'done' && review.nothing_changed === true
  const blocked = !editable || running || starting || paused || nothingNew || (waiting > 0 && review !== null)
  const shots = state?.shots.shots.length ?? 0
  const label = !auto ? `Review ${version} once` : review ? 'Review again' : 'Review'
  return (
    <section aria-label="Review" id="review-card" data-testid="review-card" className="min-w-0 space-y-3 rounded-xl border bg-card p-3.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 className="flex items-center gap-2 text-sm font-semibold"><EyeIcon className="size-4 text-muted-foreground" aria-hidden /> Review</h2>
        <Hint text="Review runs automatically after each Apply. Finish never needs it." className="ml-auto">
          <label className="flex min-h-6 cursor-pointer items-center gap-2 text-sm max-md:min-h-11">
            <Switch data-testid="review-toggle" checked={auto} disabled={toggling || state === undefined} onCheckedChange={onToggle} aria-label="Auto review" />
            Auto review
          </label>
        </Hint>
      </div>
      {error && <p role="alert" className="text-sm text-status-fail-text">{error}</p>}
      {loading && !state ? (
        <div className="h-10 animate-pulse rounded-lg bg-muted/50" aria-busy="true" />
      ) : running ? (
        <div role="status" data-testid="review-running" className="space-y-1">
          <p className="flex items-center gap-2.5 text-sm">
            <Loader2Icon className="size-4 shrink-0 animate-spin text-brand" aria-hidden />
            <span className="min-w-0 flex-1">
              {shotsRunning ? 'Taking screenshots…' : `Reviewing ${review?.version ?? version}${shots > 0 ? ` · ${plural(shots, 'screenshot', 'screenshots')}` : ''}`}
              {cost > 0 && <span data-testid="review-cost" className="text-muted-foreground"> · {formatCost(cost)} so far</span>}
            </span>
          </p>
          <p className="text-xs text-muted-foreground">Findings land in the changes list. You can keep working.</p>
        </div>
      ) : review?.status === 'failed' ? (
        <p role="alert" data-testid="review-failed" className="flex items-start gap-2 text-sm text-status-fail-text">
          <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> The review did not finish: {review.error || 'a reviewer failed'}
        </p>
      ) : !auto ? (
        <div data-testid="review-off" className="space-y-1">
          <p className="text-sm">Review is off. Applies are not reviewed; Finish never needs a review.</p>
          <p className="text-xs text-muted-foreground">Turn it on to check each new version automatically.</p>
        </div>
      ) : review === null ? (
        <p data-testid="review-none" className="text-sm text-muted-foreground">Runs after each Apply. No review yet: two reviewers look at the screenshots, the demo code and the brief.</p>
      ) : worth > 0 ? (
        <div role="status" data-testid="review-findings" className="flex items-start gap-2 rounded-lg bg-brand/10 p-2.5 text-sm">
          <InfoIcon className="mt-0.5 size-4 shrink-0 text-brand" aria-hidden />
          <span className="min-w-0 flex-1">The review of {review.version} found {plural(worth, 'thing', 'things')} worth changing. <strong className="font-semibold">Another round is worth it</strong> if you apply them.</span>
        </div>
      ) : (
        <div data-testid="review-not-needed" className="space-y-2">
          <p role="status" className="flex items-start gap-2 rounded-lg bg-status-ok/10 p-2.5 text-sm">
            <CheckCircle2Icon className="mt-0.5 size-4 shrink-0 text-status-ok-text" aria-hidden />
            <span className="min-w-0 flex-1">
              <strong className="font-semibold">Another round is not needed.</strong> The review of {review.version} found nothing that changes the design.
              {notes > 0 ? ` ${plural(notes, 'note', 'notes')} ${notes === 1 ? 'is' : 'are'} in the changes list, optional.` : ''}
            </span>
          </p>
          <Button size="sm" className="max-md:h-11" data-testid="review-approve" onClick={onApprove}>Approve screens</Button>
        </div>
      )}
      {!editable && <p className="text-xs text-muted-foreground" data-testid="review-not-latest">Only the latest version of an open design can be reviewed.</p>}
      {paused && editable && <p className="text-xs text-status-fail-text">The run budget is used up. Raise it to review.</p>}
      {editable && waiting > 0 && (
        <p data-testid="review-waiting" className="text-xs font-medium">
          {plural(waiting, 'approved change is', 'approved changes are')} waiting: apply {waiting === 1 ? 'it' : 'them'} to make {nextVersion}
        </p>
      )}
      {review?.status === 'done' && !running && (
        <div className="space-y-2">
          <RulesLine review={review} />
          {roundLine(review) && <p data-testid="review-round" className="text-xs font-medium text-muted-foreground">{roundLine(review)}</p>}
          <ReviewWarnings
            warnings={review.warnings ?? []} unreachedNames={(state?.shots.unreached ?? []).map((u) => (u.state ? `${u.screen} · ${u.state}` : u.screen))}
            editable={editable} paused={paused} retaking={retaking} asking={asking} asked={asked} onRetake={onRetake} onAskDesigner={onAskDesigner}
          />
        </div>
      )}
      <ScreenRows screens={screens} auto={auto} />
      {!running && (
        <Button variant="outline" size="sm" className="max-md:h-11" data-testid="start-review" disabled={blocked} onClick={onReview}>
          <ScanEyeIcon /> {label}
        </Button>
      )}
      {state && !running && (
        <MissingShots
          gate={state.gate} editable={editable} busy={overriding} retaking={retaking} asking={asking} asked={asked} paused={paused}
          onRetake={onRetake} onAskDesigner={onAskDesigner} onOverride={onOverride}
        />
      )}
    </section>
  )
}
