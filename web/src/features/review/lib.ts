// Pure helpers for the review feature (no React).
import type { ReviewKind, RiskLevel, StepReview } from '@/lib/api/types'
import { SETUP_TARGET } from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'

export const REVIEW_KIND_LABEL: Record<ReviewKind, string> = {
  questions: 'Questions',
  verify: 'Verify task',
  approval: 'Review',
  environment: 'Environment problem',
  ticket_changed: 'Ticket changed',
  overlap: 'Overlap',
  studio: 'Design studio',
  net: 'Safety net',
  not_done: 'Not done?',
  screenshots: 'Screenshots?',
  no_change: 'Nothing changed?',
  text_changed: 'Ticket text changed',
  web_access: 'Web access',
  more_time: 'More time',
}

/** The answers of a "ticket changed" review (the server also maps a GitHub reply to one of these). */
export const TICKET_CHANGED_CHOICES = [
  { value: 'replan', label: 'Re-plan', hint: 'The planner starts again with the new text.' },
  { value: 'continue', label: 'Continue with the new text', hint: 'The reviewers judge against the new text.' },
  { value: 'ignore', label: 'Ignore', hint: 'Carry on as before.' },
] as const

/** The answers of an "overlap" review (the server also maps a GitHub reply to one of these). */
export const OVERLAP_CHOICES = [
  { value: 'drop', label: 'Drop it', hint: 'The planner narrows the plan: that part is left to the other ticket.' },
  { value: 'wait', label: 'Wait', hint: 'Mark this ticket as blocked by the other one and put it back in Ready.' },
  { value: 'go', label: 'Go ahead', hint: 'Build it anyway.' },
] as const

/** The answers of a "not done" review (#710; the server also maps a GitHub reply to one of these). */
export const NOT_DONE_CHOICES = [
  { value: 'merge', label: 'Merge anyway', hint: 'Deliver the change as it is. The PR closes the ticket.' },
  { value: 'coder', label: 'Send back to the Coder', hint: 'The Coder runs again with your note.' },
  { value: 'planner', label: 'Send back to the Planner', hint: 'The Planner plans again with your note.' },
  { value: 'wontfix', label: "Close as won't fix", hint: 'Close the PR and the ticket. Your note, if any, is the reason.' },
  { value: 'backlog', label: 'Return to backlog', hint: 'Close the PR. The ticket stays open in the Backlog.' },
] as const

/** The answers of a "screenshots" review (#1059): accept needs a note, which is logged with the person's name. */
export const SCREENSHOTS_CHOICES = [
  { value: 'retry', label: 'Retry', hint: 'Install what is missing first. Run tests runs again and takes the shots.' },
  { value: 'accept', label: 'Accept without screenshots', hint: 'Deliver without them. Say why in the note; it is logged.' },
] as const

/** The answers of a "nothing changed" review (#1243): accept needs a note, which is logged with the person's name. */
export const NO_CHANGE_CHOICES = [
  { value: 'accept', label: 'Accept these findings', hint: 'They stop blocking and the reviews run. Say why in the note; it is logged with your name.' },
  { value: 'again', label: 'Ask the Coder again', hint: 'One more Coder round. Your note goes to it.' },
  { value: 'ticket_changed', label: 'The ticket changed', hint: 'You edited the ticket. The reviews run again and read the new text.' },
  { value: 'stop', label: 'Stop', hint: 'The run ends as failed with the findings left. Send back works on it.' },
] as const

/** The answers of a "ticket text changed" review (#1471): only the owner, in mifal, answers it. */
export const TEXT_CHANGED_CHOICES = [
  { value: 'new', label: 'Go on with the new text', hint: 'The next steps read the text as it is now, and are told what changed.' },
  { value: 'old', label: 'Go on with the old text', hint: 'The next steps read the text you said OK to. This change is not asked about again.' },
  { value: 'stop', label: 'Stop', hint: 'The run ends.' },
] as const

export function textChangedLabel(value: string | undefined): string | null {
  return TEXT_CHANGED_CHOICES.find((c) => c.value === value)?.label ?? null
}

export function noChangeLabel(value: string | undefined): string | null {
  return NO_CHANGE_CHOICES.find((c) => c.value === value)?.label ?? null
}

export function screenshotsLabel(value: string | undefined): string | null {
  return SCREENSHOTS_CHOICES.find((c) => c.value === value)?.label ?? null
}

export function notDoneLabel(value: string | undefined): string | null {
  return NOT_DONE_CHOICES.find((c) => c.value === value)?.label ?? null
}

export function overlapLabel(value: string | undefined): string | null {
  return OVERLAP_CHOICES.find((c) => c.value === value)?.label ?? null
}

export function ticketChangedLabel(value: string | undefined): string | null {
  return TICKET_CHANGED_CHOICES.find((c) => c.value === value)?.label ?? null
}

/** Card badge text: "Questions · 3", "Verify task", "Review". */
export function reviewBadgeText(kind: ReviewKind, questions: number): string {
  const base = REVIEW_KIND_LABEL[kind]
  return kind === 'questions' && questions > 0 ? `${base} · ${questions}` : base
}

/** "waiting 5m", "waiting 3h", "waiting 3d" (relative to `now`); "waiting" when there is no start. */
export function formatWaiting(since: string | null | undefined, now = Date.now()): string {
  const t = since ? Date.parse(since) : NaN
  if (Number.isNaN(t)) return 'waiting'
  const s = Math.max(0, Math.round((now - t) / 1000))
  if (s < 60) return 'waiting <1m'
  const m = Math.floor(s / 60)
  if (m < 60) return `waiting ${m}m`
  const h = Math.floor(m / 60)
  if (h < 24) return `waiting ${h}h`
  return `waiting ${Math.floor(h / 24)}d`
}

export const RISK_LABEL: Record<RiskLevel, string> = { low: 'Low risk', medium: 'Medium risk', high: 'High risk' }

export const RISK_STYLE: Record<RiskLevel, { badge: string; dot: string; text: string }> = {
  low: { badge: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25', dot: 'bg-status-ok', text: 'text-status-ok-text' },
  medium: { badge: 'bg-status-warn/15 text-status-warn-text ring-status-warn/30', dot: 'bg-status-warn', text: 'text-status-warn-text' },
  high: { badge: 'bg-status-fail/12 text-status-fail-text ring-status-fail/25', dot: 'bg-status-fail', text: 'text-status-fail-text' },
}

// ---- drafts (unsent answers survive a reload; per repo + step) ------------------------------------------------

export interface ReviewDraft { answers: string[]; note: string }

export const draftKey = (repo: string, ticket: string, seq: number, step: string) => `mifal:review-draft:${repo}:${ticket}/${seq}/${step}`

export function loadDraft(key: string, questions: number): ReviewDraft {
  const empty: ReviewDraft = { answers: Array.from({ length: questions }, () => ''), note: '' }
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) return empty
    const v = JSON.parse(raw) as Partial<ReviewDraft>
    const answers = Array.isArray(v.answers) ? v.answers.map((a) => (typeof a === 'string' ? a : '')) : []
    return {
      answers: Array.from({ length: questions }, (_, i) => answers[i] ?? ''),
      note: typeof v.note === 'string' ? v.note : '',
    }
  } catch {
    return empty
  }
}

export function saveDraft(key: string, draft: ReviewDraft): void {
  try {
    if (draft.note.trim() === '' && draft.answers.every((a) => a.trim() === '')) window.localStorage.removeItem(key)
    else window.localStorage.setItem(key, JSON.stringify(draft))
  } catch { /* storage unavailable: the draft just isn't kept */ }
}

export function clearDraft(key: string): void {
  try { window.localStorage.removeItem(key) } catch { /* ignore */ }
}

/** A ticket's open question has the id `tq<N>` (server `ticket_questions.is_ticket_id`). */
export function isTicketQuestion(q: { id: string }): boolean { return /^tq\d+$/.test(q.id) }

/** A questions review made only of the ticket's open questions: an empty answer skips them (the Planner chooses). */
export function canSkip(kind: ReviewKind, items: { id: string }[] | undefined): boolean {
  return kind === 'questions' && !!items && items.length > 0 && items.every(isTicketQuestion)
}

export function hasContent(kind: ReviewKind, draft: ReviewDraft, items?: { id: string }[]): boolean {
  if (canSkip(kind, items)) return true
  if (kind === 'environment' || kind === 'web_access') return true // an empty answer means "retry"; web access: the choices are the answer
  if (kind === 'ticket_changed' || kind === 'overlap' || kind === 'not_done' || kind === 'screenshots' || kind === 'no_change' || kind === 'text_changed') return !!draft.answers[0]?.trim() // one of the three choices
  return draft.note.trim() !== '' || (kind === 'questions' && draft.answers.some((a) => a.trim() !== ''))
}

/** Heading of an environment review: "Environment problem: Run tests" / "…: setup". */
export function environmentTitle(target: string | null | undefined, checkName: string | null | undefined): string {
  const what = target === SETUP_TARGET ? 'setup' : checkName?.trim() || null
  return what ? `Environment problem: ${what}` : 'Environment problem'
}

/** Who answered, how and when. */
export function answeredLine(r: StepReview): string {
  const who = r.answered_by ? `@${r.answered_by}` : r.answer_source === 'manager' ? 'the manager' : r.answer_source === 'autonomous' ? 'mifal' : 'you'
  const via = r.answer_source === 'github' ? 'on GitHub' : r.answer_source === 'manager' ? 'for you' : r.answer_source === 'autonomous' ? '(autonomous umbrella)' : 'in mifal'
  return `${r.closed ? 'Closed' : 'Answered'} by ${who} ${via}${r.answered_at ? ` · ${formatRelative(r.answered_at)}` : ''}`
}

