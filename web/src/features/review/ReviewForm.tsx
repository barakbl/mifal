import { useEffect, useId, useRef, useState } from 'react'
import { useAutoFocus } from '@/hooks/use-mobile'
import { Link, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { ArrowRightIcon, CheckCheckIcon, CheckIcon, CircleAlertIcon, ExternalLinkIcon, InboxIcon, RotateCwIcon, SendIcon, XIcon } from 'lucide-react'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import { useStepDetail } from '@/features/runs/hooks'
import type { AnswerReviewRequest, NotSureReason, StepReview } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { api } from '@/lib/api/client'
import { AnswerFirstNote } from './AnswerFirstNote'
import { PicksScreen } from './PicksScreen'
import { RunReviewCard } from './card/RunReviewCard'
import { QuestionOptions, recommendedOption } from './QuestionOptions'
import { isShaped, QuestionCard, QuestionContext } from './QuestionText'
import { defaultPicks, toChoices, WebHostChoices, type WebPick } from './WebHostChoices'
import { useInvalidateReview, useReviewActions, type ReviewResult } from './hooks'
import { StepTimePanel } from './StepTimePanel'
import { answeredLine, clearDraft, draftKey, canSkip, hasContent, isTicketQuestion, loadDraft, REVIEW_KIND_LABEL, saveDraft, NOT_DONE_CHOICES, notDoneLabel, SCREENSHOTS_CHOICES, screenshotsLabel, OVERLAP_CHOICES, overlapLabel, NO_CHANGE_CHOICES, noChangeLabel, TEXT_CHANGED_CHOICES, textChangedLabel, TICKET_CHANGED_CHOICES, ticketChangedLabel, type ReviewDraft } from './lib'
import { repoPath, useRepoId } from '@/lib/repo'

export interface ReviewFormProps {
  number: number
  ticket: string
  seq: number
  /** the waiting review step */
  stepId: string
  /** link to the review comment on GitHub ("Reply on GitHub instead") */
  commentUrl?: string | null
  /** `sheet`: scrolling body + pinned footer (fills its parent); `inline`: flows in the page */
  layout?: 'sheet' | 'inline'
  /** called once the answer was sent / the issue closed / returned to the backlog (or was already answered) */
  onDone?: (result: ReviewResult) => void
  /** board: reuse the board's optimistic move back to Triage */
  onReturnToBacklog?: () => Promise<void> | void
}

const isMac = typeof navigator !== 'undefined' && /mac|iphone|ipad/i.test(navigator.platform || navigator.userAgent)
const SEND_HINT = isMac ? '⌘↵' : 'Ctrl+↵'

/** Environment review: the repairer's diagnosis and the env names it needs (with a way to allow them). */
function EnvironmentDiagnosis({ review, linkSettings = false }: { review: StepReview; linkSettings?: boolean }) {
  const repo = useRepoId()
  const env = review.env_needed ?? []
  return (
    <div className="space-y-4" data-testid="review-environment">
      {review.diagnosis_md?.trim() ? (
        <section aria-label="Diagnosis" className="space-y-1.5">
          <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Diagnosis</h3>
          <div tabIndex={0} className="max-h-96 overflow-y-auto rounded-lg border bg-card px-3 py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/50" data-testid="review-diagnosis">
            <MarkdownPreview source={review.diagnosis_md} />
          </div>
        </section>
      ) : (
        <p className="text-sm text-muted-foreground">The check failed because of the environment. No diagnosis was recorded.</p>
      )}
      {env.length > 0 && (
        <section aria-label="Environment variables needed" className="space-y-1.5 rounded-lg border border-status-warn/30 bg-status-warn/8 px-3 py-2.5" data-testid="review-env-needed">
          <h3 className="text-sm font-medium">Needs environment variables</h3>
          <ul className="flex flex-wrap gap-1.5">
            {env.map((n) => <li key={n}><code className="rounded bg-background/70 px-1.5 py-0.5 font-mono text-xs ring-1 ring-foreground/10">{n}</code></li>)}
          </ul>
          <p className="text-xs text-muted-foreground">
            Allow them for agents and checks in{' '}
            {linkSettings ? (
              <Link to={repoPath(repo, '/settings')} data-testid="review-env-settings" className="font-medium text-primary underline underline-offset-2 touch-target-inline">repo settings</Link>
            ) : 'repo settings'}
            , then retry the check.
          </p>
        </section>
      )}
    </div>
  )
}

/** "#N already does …" for each ticket the change overlaps (the live form and the answered view). */
function OverlapList({ review, testId, className }: { review: StepReview; testId: string; className?: string }) {
  return (
    <ul className={cn('space-y-1.5 text-sm', className)} data-testid={testId}>
      {(review.overlaps ?? []).map((o) => (
        <li key={o.ticket}>
          <span className="font-medium">#{o.ticket}</span> already does {o.note.trim() || 'the same change'}
          {o.files.length > 0 && <span className="text-muted-foreground"> ({o.files.map((f) => <code key={f} className="mx-0.5 font-mono text-xs">{f}</code>)})</span>}
        </li>
      ))}
    </ul>
  )
}

/** "Another ticket already does this": what it does, then Drop it / Wait / Go ahead (same radio cards as above). */
function Overlap({ review, choice, onChoose, disabled }: { review: StepReview; choice: string; onChoose: (v: string) => void; disabled?: boolean }) {
  return (
    <div className="space-y-4" data-testid="review-overlap">
      <section aria-label="Overlaps" className="space-y-1.5">
        <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Already in flight</h3>
        <OverlapList review={review} testId="review-overlaps" className="rounded-lg border bg-card px-3 py-2.5" />
      </section>
      <fieldset className="space-y-2" disabled={disabled}>
        <legend className="mb-1.5 text-sm font-medium">What should happen?</legend>
        {OVERLAP_CHOICES.map((c) => (
          <label
            key={c.value}
            className={cn(
              'flex min-h-11 cursor-pointer items-start gap-2.5 rounded-lg border bg-background px-3 py-2.5 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring/50 has-disabled:cursor-not-allowed has-disabled:opacity-60',
              choice === c.value && 'border-brand/50 bg-brand/6',
            )}
          >
            <input
              type="radio"
              name="overlap-choice"
              value={c.value}
              checked={choice === c.value}
              onChange={() => onChoose(c.value)}
              className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand,currentColor)]"
              data-testid={`choice-${c.value}`}
            />
            <span className="min-w-0"><span className="block font-medium">{c.label}</span><span className="block text-xs text-muted-foreground">{c.hint}</span></span>
          </label>
        ))}
      </fieldset>
    </div>
  )
}

function notDoneHeadline(review: StepReview): string {
  return review.nothing_fixed ? 'It looks like nothing was fixed' : 'Some of the ask may be missing'
}

/** "Some of the ask may be missing" (or "It looks like nothing was fixed", signals 3-4): the reasons, then the five choices (same radio cards as the overlap review). */
function NotDone({ review, choice, onChoose, disabled }: { review: StepReview; choice: string; onChoose: (v: string) => void; disabled?: boolean }) {
  return (
    <div className="space-y-4" data-testid="review-not-done">
      <section aria-labelledby="review-not-done-headline" className="space-y-1.5">
        <h3 id="review-not-done-headline" className="text-sm font-medium" data-testid="review-not-done-headline">{notDoneHeadline(review)}</h3>
        <p className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">Why it looks unfinished</p>
        <ul className="list-disc space-y-1 rounded-lg border bg-card py-2.5 pr-3 pl-7 text-sm" data-testid="review-reasons">
          {(review.reasons ?? []).map((r, i) => <li key={i}>{r}</li>)}
        </ul>
      </section>
      <fieldset className="space-y-2" disabled={disabled}>
        <legend className="mb-1.5 text-sm font-medium">What should happen?</legend>
        {NOT_DONE_CHOICES.map((c) => (
          <label
            key={c.value}
            className={cn(
              'flex min-h-11 cursor-pointer items-start gap-2.5 rounded-lg border bg-background px-3 py-2.5 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring/50 has-disabled:cursor-not-allowed has-disabled:opacity-60',
              choice === c.value && 'border-brand/50 bg-brand/6',
            )}
          >
            <input
              type="radio"
              name="not-done-choice"
              value={c.value}
              checked={choice === c.value}
              onChange={() => onChoose(c.value)}
              className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand,currentColor)]"
              data-testid={`choice-${c.value}`}
            />
            <span className="min-w-0"><span className="block font-medium">{c.label}</span><span className="block text-xs text-muted-foreground">{c.hint}</span></span>
          </label>
        ))}
      </fieldset>
    </div>
  )
}

/** "Screenshots?" (#1059): why the design screenshots were not taken, then retry or accept without them. */
function Screenshots({ review, choice, onChoose, disabled }: { review: StepReview; choice: string; onChoose: (v: string) => void; disabled?: boolean }) {
  return (
    <div className="space-y-4" data-testid="review-screenshots">
      <section aria-labelledby="review-screenshots-headline" className="space-y-1.5">
        <h3 id="review-screenshots-headline" className="text-sm font-medium">The design screenshots could not be taken</h3>
        <ul className="list-disc space-y-1 rounded-lg border bg-card py-2.5 pr-3 pl-7 text-sm" data-testid="review-reasons">
          {(review.reasons ?? []).map((r, i) => <li key={i}>{r}</li>)}
        </ul>
      </section>
      <fieldset className="space-y-2" disabled={disabled}>
        <legend className="mb-1.5 text-sm font-medium">What should happen?</legend>
        {SCREENSHOTS_CHOICES.map((c) => (
          <label
            key={c.value}
            className={cn(
              'flex min-h-11 cursor-pointer items-start gap-2.5 rounded-lg border bg-background px-3 py-2.5 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring/50 has-disabled:cursor-not-allowed has-disabled:opacity-60',
              choice === c.value && 'border-brand/50 bg-brand/6',
            )}
          >
            <input
              type="radio"
              name="screenshots-choice"
              value={c.value}
              checked={choice === c.value}
              onChange={() => onChoose(c.value)}
              className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand,currentColor)]"
              data-testid={`choice-${c.value}`}
            />
            <span className="min-w-0"><span className="block font-medium">{c.label}</span><span className="block text-xs text-muted-foreground">{c.hint}</span></span>
          </label>
        ))}
      </fieldset>
    </div>
  )
}

/** "Ticket text changed" (#1471): another author's ticket changed after the owner said OK. The change is shown as it is. */
function TextChanged({ review, choice, onChoose, disabled }: { review: StepReview; choice: string; onChoose: (v: string) => void; disabled?: boolean }) {
  return (
    <div className="space-y-4" data-testid="review-text-changed">
      <section aria-labelledby="review-text-changed-headline" className="space-y-1.5">
        <h3 id="review-text-changed-headline" className="text-sm font-medium">The text of this ticket changed after you said OK to it</h3>
        <pre className="max-h-96 overflow-auto rounded-lg border bg-card px-3 py-2.5 text-xs break-words whitespace-pre-wrap" tabIndex={0} data-testid="review-text-diff">{review.change_md || 'The change could not be shown.'}</pre>
      </section>
      <fieldset className="space-y-2" disabled={disabled}>
        <legend className="mb-1.5 text-sm font-medium">What should happen?</legend>
        {TEXT_CHANGED_CHOICES.map((c) => (
          <label
            key={c.value}
            className={cn(
              'flex min-h-11 cursor-pointer items-start gap-2.5 rounded-lg border bg-background px-3 py-2.5 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring/50 has-disabled:cursor-not-allowed has-disabled:opacity-60',
              choice === c.value && 'border-brand/50 bg-brand/6',
            )}
          >
            <input
              type="radio" name="text-changed-choice" value={c.value} checked={choice === c.value} onChange={() => onChoose(c.value)}
              className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand,currentColor)]" data-testid={`choice-${c.value}`}
            />
            <span className="min-w-0"><span className="block font-medium">{c.label}</span><span className="block text-xs text-muted-foreground">{c.hint}</span></span>
          </label>
        ))}
      </fieldset>
    </div>
  )
}

/** "Nothing changed?" (#1243): the blocking findings the Coder changed nothing for, its own reason, then four answers. */
function NoChange({ review, choice, onChoose, disabled }: { review: StepReview; choice: string; onChoose: (v: string) => void; disabled?: boolean }) {
  return (
    <div className="space-y-4" data-testid="review-no-change">
      <section aria-labelledby="review-no-change-headline" className="space-y-1.5">
        <h3 id="review-no-change-headline" className="text-sm font-medium">The Coder changed nothing for these findings (confirmed, or raised again on the same code)</h3>
        <ul className="list-disc space-y-1 rounded-lg border bg-card py-2.5 pr-3 pl-7 text-sm" data-testid="review-reasons">
          {(review.reasons ?? []).map((r, i) => <li key={i}>{r}</li>)}
        </ul>
      </section>
      {review.coder_says?.trim() && (
        <section aria-label="What the Coder says" className="space-y-1.5">
          <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">What the Coder says</h3>
          <div className="rounded-lg border bg-card px-3 py-2.5 text-sm" data-testid="review-coder-says"><MarkdownPreview source={review.coder_says} /></div>
        </section>
      )}
      <fieldset className="space-y-2" disabled={disabled}>
        <legend className="mb-1.5 text-sm font-medium">What should happen?</legend>
        {NO_CHANGE_CHOICES.map((c) => (
          <label
            key={c.value}
            className={cn(
              'flex min-h-11 cursor-pointer items-start gap-2.5 rounded-lg border bg-background px-3 py-2.5 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring/50 has-disabled:cursor-not-allowed has-disabled:opacity-60',
              choice === c.value && 'border-brand/50 bg-brand/6',
            )}
          >
            <input
              type="radio"
              name="no-change-choice"
              value={c.value}
              checked={choice === c.value}
              onChange={() => onChoose(c.value)}
              className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand,currentColor)]"
              data-testid={`choice-${c.value}`}
            />
            <span className="min-w-0"><span className="block font-medium">{c.label}</span><span className="block text-xs text-muted-foreground">{c.hint}</span></span>
          </label>
        ))}
      </fieldset>
    </div>
  )
}

/** "The ticket changed while it ran": what changed, then one of three choices (radio group, 44px targets on mobile). */
function TicketChanged({ review, choice, onChoose, disabled }: { review: StepReview; choice: string; onChoose: (v: string) => void; disabled?: boolean }) {
  return (
    <div className="space-y-4" data-testid="review-ticket-changed">
      <section aria-label="What changed" className="space-y-1.5">
        <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">What changed</h3>
        <div tabIndex={0} className="max-h-96 overflow-y-auto rounded-lg border bg-card px-3 py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/50" data-testid="review-change">
          <MarkdownPreview source={review.change_md?.trim() || '_The text of the ticket changed._'} />
        </div>
      </section>
      <fieldset className="space-y-2" disabled={disabled}>
        <legend className="mb-1.5 text-sm font-medium">What should happen?</legend>
        {TICKET_CHANGED_CHOICES.map((c) => (
          <label
            key={c.value}
            className={cn(
              'flex min-h-11 cursor-pointer items-start gap-2.5 rounded-lg border bg-background px-3 py-2.5 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring/50 has-disabled:cursor-not-allowed has-disabled:opacity-60',
              choice === c.value && 'border-brand/50 bg-brand/6',
            )}
          >
            <input
              type="radio"
              name="ticket-changed-choice"
              value={c.value}
              checked={choice === c.value}
              onChange={() => onChoose(c.value)}
              className="mt-0.5 size-4 shrink-0 accent-[var(--color-brand,currentColor)]"
              data-testid={`choice-${c.value}`}
            />
            <span className="min-w-0"><span className="block font-medium">{c.label}</span><span className="block text-xs text-muted-foreground">{c.hint}</span></span>
          </label>
        ))}
      </fieldset>
    </div>
  )
}

/** Read-only view of a finished review: the questions (or the report) with the answers. */
export function ReviewAnswers({ review, output }: { review: StepReview; output?: string | null }) {
  const answered = review.answers.some((a) => a.trim())
  return (
    <div className="space-y-3" data-testid="review-answers">
      <p className="text-xs text-muted-foreground" data-testid="review-answered-by">{answeredLine(review)}</p>
      {review.kind === 'environment' && <EnvironmentDiagnosis review={review} />}
      {review.kind === 'ticket_changed' && (
        <div className="space-y-2" data-testid="review-ticket-changed-answer">
          {review.change_md?.trim() && <div className="max-h-80 overflow-y-auto rounded-lg border bg-card px-3 py-2.5"><MarkdownPreview source={review.change_md} /></div>}
          <p className="text-sm">Choice: <span className="font-medium">{ticketChangedLabel(review.answers[0]) ?? 'none'}</span></p>
        </div>
      )}
      {review.kind === 'not_done' && (
        <div className="space-y-2" data-testid="review-not-done-answer">
          <ul className="list-disc space-y-1 pl-5 text-sm">{(review.reasons ?? []).map((r, i) => <li key={i}>{r}</li>)}</ul>
          <p className="text-sm">Choice: <span className="font-medium">{notDoneLabel(review.answers[0]) ?? 'none'}</span></p>
        </div>
      )}
      {review.kind === 'screenshots' && (
        <div className="space-y-2" data-testid="review-screenshots-answer">
          <ul className="list-disc space-y-1 pl-5 text-sm">{(review.reasons ?? []).map((r, i) => <li key={i}>{r}</li>)}</ul>
          <p className="text-sm">Choice: <span className="font-medium">{screenshotsLabel(review.answers[0]) ?? 'none'}</span></p>
        </div>
      )}
      {review.kind === 'no_change' && (
        <div className="space-y-2" data-testid="review-no-change-answer">
          <ul className="list-disc space-y-1 pl-5 text-sm">{(review.reasons ?? []).map((r, i) => <li key={i}>{r}</li>)}</ul>
          <p className="text-sm">Choice: <span className="font-medium">{noChangeLabel(review.answers[0]) ?? 'none'}</span></p>
        </div>
      )}
      {review.kind === 'text_changed' && (
        <p className="text-sm" data-testid="review-text-changed-answer">Choice: <span className="font-medium">{textChangedLabel(review.answers[0]) ?? 'none'}</span></p>
      )}
      {review.kind === 'overlap' && (
        <div className="space-y-2" data-testid="review-overlap-answer">
          {(review.overlaps ?? []).length > 0 && <OverlapList review={review} testId="review-overlaps-answered" />}
          <p className="text-sm">Choice: <span className="font-medium">{overlapLabel(review.answers[0]) ?? 'none'}</span></p>
        </div>
      )}
      {review.kind === 'questions' ? (
        <ol className="space-y-3">
          {review.questions.map((q, i) => (
            <li key={i} className="space-y-1.5 rounded-lg border bg-card px-3 py-2.5">
              <div className="flex gap-2">
                <span className="font-mono text-xs text-muted-foreground tabular-nums">{i + 1}.</span>
                <div className="min-w-0 flex-1"><MarkdownPreview source={q} /></div>
              </div>
              {isShaped(review.question_items?.[i]) && (
                <details className="group text-xs" data-testid={`review-whole-question-${i}`}>
                  <summary className="flex min-h-9 cursor-pointer items-center text-muted-foreground underline-offset-2 hover:underline">Show the whole question</summary>
                  <QuestionCard item={review.question_items![i]} className="pt-1.5" />
                </details>
              )}
              <div className="rounded-md bg-muted/60 px-2.5 py-1.5">
                {review.answers[i]?.trim() ? <MarkdownPreview source={review.answers[i]} /> : <p className="text-xs text-muted-foreground italic">No answer</p>}
              </div>
            </li>
          ))}
        </ol>
      ) : review.kind === 'environment' || review.kind === 'ticket_changed' || review.kind === 'overlap' || review.kind === 'not_done' || review.kind === 'screenshots' || review.kind === 'no_change' || review.kind === 'text_changed' ? null : (
        output?.trim() && <div className="max-h-80 overflow-y-auto rounded-lg border bg-card px-3 py-2.5"><MarkdownPreview source={output} /></div>
      )}
      {review.note.trim() && (
        <div className="space-y-1">
          <p className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">{review.closed ? 'Closing note' : 'Note'}</p>
          <div className="rounded-md bg-muted/60 px-2.5 py-1.5"><MarkdownPreview source={review.note} /></div>
        </div>
      )}
      {!answered && !review.note.trim() && !review.closed && <p className="text-xs text-muted-foreground italic">Nothing was written.</p>}
    </div>
  )
}

/** Loads the waiting step and renders the answer form once it is there (so draft state starts from the data). */
export function ReviewForm(props: ReviewFormProps) {
  const q = useStepDetail(props.ticket, props.seq, props.stepId)
  if (q.isPending) {
    return (
      <div className="space-y-3 p-4 sm:p-5" aria-busy="true" aria-label="Loading questions" data-testid="review-loading">
        <Skeleton className="h-4 w-2/3" />
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="h-20 w-full" />
      </div>
    )
  }
  if (q.isError || !q.data) {
    return (
      <div role="alert" className="m-4 flex flex-col items-start gap-3 rounded-lg bg-status-fail/8 p-4 text-sm ring-1 ring-status-fail/25 ring-inset sm:m-5" data-testid="review-error">
        <p>Couldn’t load the questions. <span className="text-muted-foreground">{(q.error as Error | null)?.message}</span></p>
        <Button size="sm" variant="outline" onClick={() => void q.refetch()} disabled={q.isFetching}><RotateCwIcon className={cn(q.isFetching && 'animate-spin')} /> Retry</Button>
      </div>
    )
  }
  const review = q.data.review
  if (!review) {
    return <p className="p-4 text-sm text-muted-foreground sm:p-5" data-testid="review-missing">This step has no review details.</p>
  }
  if (review.kind === 'more_time' && !review.answered_at) {  // #1405: three buttons, no text: only a person gives time
    return (
      <div className="space-y-4 p-4 sm:p-5" data-testid="more-time-review">
        {q.data.output?.trim() && (
          <div tabIndex={0} className="max-h-96 overflow-y-auto rounded-lg border bg-card px-3 py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/50" data-testid="review-output">
            <MarkdownPreview source={q.data.output} />
          </div>
        )}
        <StepTimePanel number={props.number} ticket={props.ticket} seq={props.seq} stepId={review.source_step ?? undefined} onDone={() => props.onDone?.('sent')} />
      </div>
    )
  }
  return <ReviewFormBody {...props} review={review} output={q.data.output} />
}

function ReviewFormBody({
  number, ticket, seq, stepId, commentUrl, layout = 'sheet', onDone, onReturnToBacklog, review, output,
}: ReviewFormProps & { review: StepReview; output: string | null }) {
  const autoFocusOk = useAutoFocus()
  const repo = useRepoId()
  const key = draftKey(repo, ticket, seq, stepId)
  const questions = review.kind === 'questions' ? review.questions : []
  const [params] = useSearchParams()
  const suggested = params.get('draft') // "Write my own" in the inbox: the manager's draft is the starting text
  const [draft, setDraft] = useState<ReviewDraft>(() => {
    const d = loadDraft(key, review.kind === 'ticket_changed' || review.kind === 'overlap' || review.kind === 'not_done' || review.kind === 'screenshots' || review.kind === 'no_change' || review.kind === 'text_changed' ? 1 : questions.length) // ticket_changed: answers[0] is the choice
    if (!suggested || d.note.trim() !== '' || d.answers.some((x) => x.trim() !== '')) return d // a saved draft wins
    if (review.kind === 'questions' && d.answers.length > 0) return { ...d, answers: d.answers.map((x, i) => (i === 0 ? suggested : x)) }
    return { ...d, note: suggested }
  })
  // several questions: the manager's draft went into the first answer only; say so, so the empty boxes make sense
  const [draftSeeded] = useState(() => !!suggested && review.kind === 'questions' && questions.length > 1 && draft.answers[0] === suggested)
  const webHosts = (review.web_hosts ?? []).filter((h) => h.status === 'open')
  const [webPicks, setWebPicks] = useState<Record<string, WebPick>>(() => defaultPicks(webHosts))
  const [confirm, setConfirm] = useState<null | 'close' | 'backlog'>(null)
  const [closeNote, setCloseNote] = useState('')
  const [stale, setStale] = useState(false)
  const { answer, close, backlog, busy } = useReviewActions(number, ticket, seq)
  const formId = useId()
  const closeBtn = useRef<HTMLButtonElement>(null)
  const wasConfirming = useRef(false)

  const finished = !!review.answered_at || review.closed
  // #1473 answer first: the round of this question; nothing says which answer mifal would pick until the first picks are in
  const round = review.kind === 'questions' && !finished && review.picks && review.picks.state !== 'sent' ? review.picks : null
  const invalidateReview = useInvalidateReview(number, ticket, seq)
  const roundQ = (i: number) => round?.questions.find((x) => x.id === review.question_items?.[i]?.id)
  const githubUrl = commentUrl ?? review.comment_url ?? null
  const needsWhy = (review.kind === 'screenshots' || review.kind === 'no_change') && draft.answers[0] === 'accept' && draft.note.trim() === '' // the waiver / the acceptance is logged with its why
  // first picks already stored (the CLI, another device, the other questions after "ask again"): shown as made, and not sent again
  const lockedAnswer = (i: number): string | null => {
    const f = roundQ(i)?.first
    if (!f) return null
    if (f.skipped) return ''
    return f.option ? (review.question_items?.[i]?.options.find((o) => o.id === f.option)?.label ?? f.option) : (f.text ?? '')
  }
  const shownAnswer = (i: number) => lockedAnswer(i) ?? draft.answers[i] ?? ''
  const roundReady = !!round && review.questions.every((_, i) => lockedAnswer(i) !== null || (draft.answers[i] ?? '').trim() !== '' || (!!review.question_items?.[i] && isTicketQuestion(review.question_items[i])))
  const canSend = (round ? roundReady : hasContent(review.kind, draft, review.question_items)) && !needsWhy && !busy && !stale
  // "Write my own" seeds the note of a choice-only review: say why Send is still off
  const needsChoice = (review.kind === 'ticket_changed' || review.kind === 'overlap' || review.kind === 'not_done' || review.kind === 'screenshots' || review.kind === 'no_change' || review.kind === 'text_changed') && !draft.answers[0]?.trim() && draft.note.trim() !== ''
  const update = (next: ReviewDraft) => { setDraft(next); saveDraft(key, next) }

  // return focus to the button that opened the confirm step
  useEffect(() => {
    if (wasConfirming.current && confirm === null) closeBtn.current?.focus()
    wasConfirming.current = confirm !== null
  }, [confirm])

  const settle = (r: ReviewResult) => {
    if (r === 'stale') setStale(true)
    if (r === 'sent' || r === 'closed') clearDraft(key)
    if (r !== 'error' && r !== 'stale') onDone?.(r) // stale: stay, so the "Already answered" note is seen
  }
  const sendFirst = async () => {
    if (!round) return
    const items = review.question_items ?? []
    const picks = draft.answers.flatMap((a, i) => {
      if (lockedAnswer(i) !== null) return [] // a first pick is never changed: only the questions without one are sent
      const o = items[i]?.options.find((x) => x.label === a.trim())
      return [o ? { question: items[i].id, option: o.id } : { question: items[i]?.id ?? `q${i + 1}`, text: a.trim() }] // "" on a question of the ticket skips it
    })
    try {
      const res = await api.postPicks(repo, number, 'first', { round: round.round, picks, note: draft.note.trim() })
      invalidateReview()
      if (res.state === 'sent') { clearDraft(key); toast.success(`Answer sent. #${number} is resuming. mifal picked the same.`); onDone?.('sent') }
    } catch (e) {
      toast.error('Could not store your picks', { description: e instanceof Error ? e.message : undefined })
      invalidateReview()
    }
  }
  const notSure = async (i: number, reason?: NotSureReason) => {
    const id = review.question_items?.[i]?.id
    if (!round || !id) return
    try {
      await api.postPicks(repo, number, 'reveal', { round: round.round, question: id, reason: reason ?? null })
      invalidateReview()
    } catch (e) { toast.error('Could not show mifal’s pick', { description: e instanceof Error ? e.message : undefined }) }
  }
  const send = async () => {
    if (!canSend) return
    if (round) return void (await sendFirst())
    settle(await answer.mutateAsync({
      answers: review.kind === 'questions' || review.kind === 'ticket_changed' || review.kind === 'overlap' || review.kind === 'not_done' || review.kind === 'screenshots' || review.kind === 'no_change' || review.kind === 'text_changed' ? draft.answers.map((a) => a.trim()) : [],
      note: draft.note.trim(),
      ...(webHosts.length > 0 ? { web_choices: toChoices(webHosts, webPicks) } : {}),
    }))
  }
  /** "Send" of the review card: the `coder` choice with the note, model and effort of the card */
  const sendBack = async (body: AnswerReviewRequest) => {
    const r = await answer.mutateAsync(body)
    if (r === 'error') throw new Error('Could not send it back. Try again.')
    settle(r)
  }
  // "Accept all recommended": every question with a recommendation gets it; with none left open the answer goes at once
  const recommendedCount = review.question_items?.filter((q) => recommendedOption(q)).length ?? 0
  const acceptAll = async () => {
    if (busy || stale) return
    const answers = review.questions.map((_, i) => draft.answers[i]?.trim() ? draft.answers[i] : (recommendedOption(review.question_items?.[i])?.label ?? ''))
    update({ ...draft, answers })
    if (answers.every((a) => a.trim() !== '')) {
      settle(await answer.mutateAsync({ answers: answers.map((a) => a.trim()), note: draft.note.trim() }))
    } else {
      toast.info('Some questions have no recommendation: answer them to send.')
    }
  }
  const closeIssue = async () => settle(await close.mutateAsync({ note: closeNote.trim() }))
  const returnToBacklog = async () => {
    if (onReturnToBacklog) {
      await onReturnToBacklog()
      clearDraft(key)
      onDone?.('closed')
    } else {
      settle(await backlog.mutateAsync())
    }
  }

  const shapedQuestions = review.kind === 'questions' && !!review.question_items?.some((q) => isShaped(q))
  // #1474: with the shape of a question the recommendation comes last, so the manager's card, "Accept all recommended"
  // and the skip hint come after the questions; an old question keeps them on top
  const aside = (
    <>
      {(review.kind === 'not_done' || review.kind === 'questions') && !stale && (
        <RunReviewCard repo={repo} number={number} ticket={ticket} seq={seq} onSend={sendBack} onApplied={settle} />
      )}
      {review.kind === 'questions' && recommendedCount > 0 && !round && (
        <div className="space-y-1.5" data-testid="accept-all">
          <Button type="button" variant="outline" className="w-full max-md:h-11 sm:w-auto" disabled={stale || busy} onClick={() => void acceptAll()} data-testid="accept-all-recommended">
            <CheckCheckIcon /> Accept all recommended
          </Button>
          {recommendedCount < review.questions.length && (
            <p className="text-xs text-muted-foreground" data-testid="accept-all-hint">
              {review.questions.length - recommendedCount} of {review.questions.length} questions have no recommendation: answer them, then send.
            </p>
          )}
        </div>
      )}
      {draftSeeded && (
        <p className="text-xs text-muted-foreground" data-testid="review-draft-note">Prefilled from the manager’s draft: it is in the first answer only. Edit it or move it to the question it belongs to.</p>
      )}
      {(canSkip(review.kind, review.question_items) || (!!round && !!review.question_items?.some((q) => isTicketQuestion(q)))) && (
        <p className="text-xs text-muted-foreground" data-testid="review-skip-hint">Leave an answer empty to skip it: the Planner chooses.</p>
      )}
    </>
  )

  if (review.kind === 'questions' && !finished && review.picks?.state === 'compare') {  // #1473: the second screen; also after the page was closed in between
    return <PicksScreen number={number} ticket={ticket} seq={seq} onDone={onDone} />
  }
  const sheet = layout === 'sheet'
  const moveLinks = shapedQuestions && sheet // #1474: on a phone the links go to the end of the scroll area, so the first answer fits the screen
  const body = (
    finished ? (
      <ReviewAnswers review={review} output={output} />
    ) : (
      <div className="space-y-5">
        {review.instructions?.trim() && (
          <div className="rounded-lg border border-brand/25 bg-brand/6 px-3 py-2.5 text-sm" data-testid="review-instructions">
            <MarkdownPreview source={review.instructions} />
          </div>
        )}
        {stale && (
          <div role="alert" className="flex items-start gap-2 rounded-lg bg-status-warn/10 px-3 py-2.5 text-sm ring-1 ring-status-warn/30 ring-inset" data-testid="review-stale">
            <CircleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
            <p><span className="font-medium">Already answered.</span> <span className="text-muted-foreground">Someone replied first (on GitHub or in another tab). The run is continuing.</span></p>
          </div>
        )}
        {review.kind === 'environment' && <EnvironmentDiagnosis review={review} linkSettings />}
        {!shapedQuestions && aside}
        {review.kind === 'questions' ? (
          <>
            {round && <AnswerFirstNote />}
            <ol className="space-y-5" aria-label="Questions">
              {review.questions.map((qn, i) => {
                const item = review.question_items?.[i]
                const number = (
                  <span className="mt-px grid size-5 shrink-0 place-items-center rounded-full bg-muted font-mono text-[11px] font-medium text-muted-foreground tabular-nums" aria-hidden>{i + 1}</span>
                )
                return (
                  <li key={i} className="space-y-2">
                    {isShaped(item) ? (
                      <QuestionContext item={item} index={i} questionId={`${formId}-q${i}`} lead={number} />
                    ) : (
                      <div className="flex gap-2">
                        {number}
                        <div className="min-w-0 flex-1 text-sm" id={`${formId}-q${i}`}><MarkdownPreview source={qn} /></div>
                      </div>
                    )}
                    <QuestionOptions
                      index={i}
                      item={item}
                      answer={shownAnswer(i)}
                      onAnswer={(a) => update({ ...draft, answers: draft.answers.map((x, j) => (j === i ? a : x)) })}
                      disabled={stale || lockedAnswer(i) !== null}
                      labelledBy={`${formId}-q${i}`}
                      notSure={round ? { shown: !!roundQ(i)?.not_sure, reason: roundQ(i)?.reason ?? null, onShow: () => void notSure(i), onReason: (r) => void notSure(i, r) } : undefined}
                    />
                  </li>
                )
              })}
            </ol>
            {shapedQuestions && aside}
          </>
        ) : review.kind === 'ticket_changed' ? (
          <TicketChanged review={review} choice={draft.answers[0] ?? ''} onChoose={(v) => update({ ...draft, answers: [v] })} disabled={stale} />
        ) : review.kind === 'overlap' ? (
          <Overlap review={review} choice={draft.answers[0] ?? ''} onChoose={(v) => update({ ...draft, answers: [v] })} disabled={stale} />
        ) : review.kind === 'not_done' ? (
          <NotDone review={review} choice={draft.answers[0] ?? ''} onChoose={(v) => update({ ...draft, answers: [v] })} disabled={stale} />
        ) : review.kind === 'no_change' ? (
          <NoChange review={review} choice={draft.answers[0] ?? ''} onChoose={(v) => update({ ...draft, answers: [v] })} disabled={stale} />
        ) : review.kind === 'text_changed' ? (
          <TextChanged review={review} choice={draft.answers[0] ?? ''} onChoose={(v) => update({ ...draft, answers: [v] })} disabled={stale} />
        ) : review.kind === 'screenshots' ? (
          <Screenshots review={review} choice={draft.answers[0] ?? ''} onChoose={(v) => update({ ...draft, answers: [v] })} disabled={stale} />
        ) : review.kind === 'environment' ? null : (
          <div className="space-y-4">
            {output?.trim() ? (
              <section aria-label={review.kind === 'verify' ? 'Report' : 'Output to review'} className="space-y-1.5">
                <h3 className="text-[11px] font-medium tracking-wide text-muted-foreground uppercase">{review.kind === 'verify' ? 'Report' : 'To review'}</h3>
                <div tabIndex={0} className="max-h-96 overflow-y-auto rounded-lg border bg-card px-3 py-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/50" data-testid="review-output">
                  <MarkdownPreview source={output} />
                </div>
              </section>
            ) : (
              <p className="text-sm text-muted-foreground">Nothing to show for this step.</p>
            )}
          </div>
        )}
        {webHosts.length > 0 && (
          <section className="space-y-2" data-testid="review-web-hosts" aria-label="Web access">
            <h3 className="text-sm font-medium">{review.kind === 'web_access' ? 'The agent needs to read' : 'Web access the plan asks for'}</h3>
            <WebHostChoices hosts={webHosts} picks={webPicks} onChange={setWebPicks} disabled={stale} />
          </section>
        )}
        {review.kind === 'web_access' ? null : review.kind === 'environment' || review.kind === 'ticket_changed' || review.kind === 'overlap' || review.kind === 'not_done' || review.kind === 'screenshots' || review.kind === 'no_change' || review.kind === 'text_changed' ? (
          <div className="space-y-1.5">
            <label htmlFor={`${formId}-note`} className="text-sm font-medium">Note <span className="font-normal text-muted-foreground">{review.kind === 'screenshots' || review.kind === 'no_change' ? '(required to accept)' : '(optional)'}</span></label>
            <Textarea
              id={`${formId}-note`}
              value={draft.note}
              onChange={(e) => update({ ...draft, note: e.target.value })}
              placeholder={review.kind === 'screenshots' ? 'Why you accept it without screenshots. It is logged with your name' : review.kind === 'no_change' ? 'Why you accept the findings, or what the Coder should do. Accepting is logged with your name' : review.kind === 'ticket_changed' || review.kind === 'overlap' || review.kind === 'not_done' ? 'Anything the next step should know. It is kept with the run' : 'What did you change? It is kept with the run'}
              disabled={stale}
              data-testid="review-note"
              className="max-h-48 min-h-16 bg-background md:text-sm"
            />
          </div>
        ) : review.kind !== 'questions' ? (
          <div className="space-y-1.5">
            <label htmlFor={`${formId}-note`} className="text-sm font-medium">Note</label>
            <Textarea
              id={`${formId}-note`}
              value={draft.note}
              onChange={(e) => update({ ...draft, note: e.target.value })}
              placeholder={review.kind === 'verify' ? 'What should happen next? It goes to the Planner with the report.' : 'Anything the next step should know'}
              disabled={stale}
              data-testid="review-note"
              className="max-h-64 min-h-20 bg-background md:text-sm"
            />
          </div>
        ) : (
          <div className="space-y-1.5">
            <label htmlFor={`${formId}-note`} className="text-sm font-medium">Extra note <span className="font-normal text-muted-foreground">(optional)</span></label>
            <Textarea
              id={`${formId}-note`}
              value={draft.note}
              onChange={(e) => update({ ...draft, note: e.target.value })}
              placeholder="Anything else the Planner should know"
              disabled={stale}
              data-testid="review-note"
              className="max-h-48 min-h-16 bg-background md:text-sm"
            />
          </div>
        )}
        {moveLinks && (
          <div className="space-y-1 sm:hidden" data-testid="review-links-end">
            <p className="text-xs text-muted-foreground" data-testid="review-backlog-hint-end">Back to Triage removes the board; the ticket goes to the Triage page.</p>
            {githubUrl && (
              <a href={githubUrl} target="_blank" rel="noreferrer noopener" data-testid="review-github-end" className={cn(buttonVariants({ variant: 'link' }), 'h-10 w-full justify-center text-muted-foreground')}>
                Reply on GitHub instead <ExternalLinkIcon className="size-3" />
              </a>
            )}
          </div>
        )}
      </div>
    )
  )

  const footer = finished ? null : confirm ? (
    <div className="space-y-3" data-testid="review-confirm" role="group" aria-label={confirm === 'close' ? 'Confirm closing' : 'Confirm returning to the backlog'}>
      {confirm === 'close' ? (
        <>
          <p className="text-sm"><span className="font-medium">Close #{number} with nothing to do?</span> <span className="text-muted-foreground">The run ends without a pull request and the GitHub issue is closed.</span></p>
          <div className="space-y-1.5">
            <label htmlFor={`${formId}-close-note`} className="text-xs font-medium text-muted-foreground">Comment on the issue (optional)</label>
            <Textarea
              id={`${formId}-close-note`}
              autoFocus={autoFocusOk}
              value={closeNote}
              onChange={(e) => setCloseNote(e.target.value)}
              placeholder="Closed from mifal: nothing to do"
              data-testid="close-note"
              className="max-h-40 min-h-14 bg-background md:text-sm"
            />
          </div>
        </>
      ) : (
        <p className="text-sm"><span className="font-medium">Send #{number} back to Triage?</span> <span className="text-muted-foreground">Removes the board; the ticket goes to the Triage page. The waiting run is cancelled. Your unsent answers stay as a draft.</span></p>
      )}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="ghost" className="max-md:h-11" onClick={() => setConfirm(null)} disabled={busy} data-testid="confirm-back">Back</Button>
        {confirm === 'close' ? (
          <Button variant="destructive" className="max-md:h-11" onClick={() => void closeIssue()} disabled={busy} data-testid="confirm-close">
            <CheckIcon /> {close.isPending ? 'Closing…' : 'Close issue'}
          </Button>
        ) : (
          <Button variant="destructive" className="max-md:h-11" autoFocus={autoFocusOk} onClick={() => void returnToBacklog()} disabled={busy} data-testid="confirm-backlog">
            <InboxIcon /> {backlog.isPending ? 'Sending…' : 'Back to Triage'}
          </Button>
        )}
      </div>
    </div>
  ) : (
    <div className="space-y-3">
      {needsWhy && <p className="text-xs text-muted-foreground" data-testid="review-needs-why">{review.kind === 'no_change' ? 'Say why you accept the findings.' : 'Say why you accept it without screenshots.'}</p>}
      {needsChoice && <p id={`${formId}-pick`} className="text-xs text-muted-foreground" data-testid="review-pick-choice">Pick a choice to send.</p>}
      <Button className="w-full max-md:h-11 sm:w-auto" onClick={() => void send()} disabled={!canSend} aria-describedby={needsChoice ? `${formId}-pick` : undefined} data-testid="review-send" aria-keyshortcuts="Control+Enter Meta+Enter">
        {answer.isPending ? <RotateCwIcon className="animate-spin" /> : review.kind === 'environment' ? <RotateCwIcon /> : <SendIcon />}
        {answer.isPending ? (review.kind === 'environment' ? 'Retrying…' : 'Sending…') : review.kind === 'environment' ? 'Retry check' : 'Send & continue'}
        {!answer.isPending && <kbd className="ml-1 hidden rounded bg-primary-foreground/15 px-1 font-sans text-[10px] font-medium sm:inline" aria-hidden>{SEND_HINT}</kbd>}
      </Button>
      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
        <Button ref={closeBtn} variant="outline" className="max-md:h-11 max-sm:h-auto max-sm:min-h-11 max-sm:px-2 max-sm:py-1.5 max-sm:whitespace-normal" onClick={() => setConfirm('close')} disabled={busy} data-testid="review-close">
          <XIcon /> Close: nothing to do
        </Button>
        <Button variant="outline" className="max-md:h-11 max-sm:px-2 sm:border-transparent sm:bg-transparent sm:shadow-none" onClick={() => setConfirm('backlog')} disabled={busy} data-testid="review-backlog">
          <InboxIcon /> Back to Triage
        </Button>
        <p className={cn('col-span-2 text-xs text-muted-foreground sm:order-last sm:w-full', moveLinks && 'max-sm:hidden')} data-testid="review-backlog-hint">Back to Triage removes the board; the ticket goes to the Triage page.</p>
        {githubUrl && (
          <a href={githubUrl} target="_blank" rel="noreferrer noopener" data-testid="review-github" className={cn(buttonVariants({ variant: 'link' }), 'col-span-2 h-10 justify-center text-muted-foreground sm:ml-auto sm:h-9 sm:justify-start', moveLinks && 'max-sm:hidden')}>
            Reply on GitHub instead <ExternalLinkIcon className="size-3" />
          </a>
        )}
      </div>
    </div>
  )

  return (
    <div
      className={cn(sheet ? 'flex min-h-0 flex-1 flex-col' : 'space-y-4')}
      data-testid="review-form"
      data-kind={review.kind}
      // Cmd/Ctrl+Enter only, not useComposerKeys: the answers here are long, multi-line text areas (and there are several
      // per form), so a plain Enter must stay a newline on every device
      onKeyDown={(e) => {
        if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !confirm && !finished) { e.preventDefault(); void send() }
      }}
    >
      <div className={cn(sheet && 'min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 sm:p-5')}>{body}</div>
      {footer && (
        <div className={cn(sheet ? 'border-t bg-popover p-4 pb-4 sm:px-5' : 'border-t pt-4')}>{footer}</div>
      )}
      {finished && sheet && (
        <div className="flex justify-end border-t p-4 pb-4">
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground"><ArrowRightIcon className="size-3.5" aria-hidden /> {REVIEW_KIND_LABEL[review.kind]} finished</p>
        </div>
      )}
    </div>
  )
}
