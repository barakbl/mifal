import type { ReactNode } from 'react'
import type { PlannerQuestion, QuestionOption } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/**
 * The text of a question with the shape of #1474: where we are, what, why it matters, the question, each answer
 * (a label, what you get, the catch), whether it can be changed later, and last what mifal would pick. One place
 * draws it, so the run page, the Inbox and the step view show the same order.
 */

/** The question has any of the new parts (an old question has none and is shown as before). */
export function isShaped(q: PlannerQuestion | undefined): q is PlannerQuestion {
  if (!q) return false
  return !!(q.where_we_are?.trim() || q.what?.trim() || q.why_matters?.trim() || q.options.some((o) => o.you_get?.trim() || o.catch?.trim()))
}

function recommended(q: PlannerQuestion): QuestionOption | null {
  if (!q.recommended) return null
  return q.options.find((o) => o.id === q.recommended || o.label === q.recommended) ?? null
}

/** "Easy to change later[: note]." or "Hard to change later, because note." ('' when it is not known). */
export function changeLine(q: PlannerQuestion): string {
  if (q.reversible == null) return ''
  const note = (q.change_note ?? '').trim().replace(/\.$/, '')
  if (q.reversible) return note ? `Easy to change later: ${note}.` : 'Easy to change later.'
  return note ? `Hard to change later, because ${note.replace(/^because\s+/i, '')}.` : 'Hard to change later.'
}

/** "mifal would pick: LABEL, because WHY." ('' when there is no recommendation). */
export function pickLine(q: PlannerQuestion): string {
  const pick = recommended(q)
  if (!pick) return ''
  const why = (q.recommended_why ?? '').trim().replace(/^because\s+/i, '').replace(/\.$/, '')
  return why ? `mifal would pick: ${pick.label}, because ${why}.` : `mifal would pick: ${pick.label}.`
}

const sentence = (t: string) => { const x = t.trim(); return !x || /[.!?]$/.test(x) ? x : `${x}.` }

function Part({ name, text, testId }: { name: string; text: string | undefined; testId?: string }) {
  if (!text?.trim()) return null
  return <p className="text-sm leading-snug break-words" data-testid={testId}><strong className="font-semibold">{name}:</strong> {sentence(text)}</p>
}

/** Where we are, what, why it matters (inline bold headings), then the question in larger semibold text. */
export function QuestionContext({ item, questionId, lead, index }: {
  item: PlannerQuestion
  /** the id of the element that holds the question (an answer group is labelled by it) */
  questionId?: string
  /** drawn at the start of the question line, e.g. the number */
  lead?: ReactNode
  index?: number
}) {
  const t = (k: string) => (index === undefined ? undefined : `question-${index}-${k}`)
  return (
    <div className="space-y-1.5" data-testid={index === undefined ? undefined : `question-text-${index}`}>
      <Part name="Where we are" text={item.where_we_are} testId={t('where')} />
      <Part name="What" text={item.what} testId={t('what')} />
      <Part name="Why it matters" text={item.why_matters} testId={t('why')} />
      <div className="flex gap-2 pt-1">
        {lead}
        <p id={questionId} className="min-w-0 flex-1 text-base leading-snug font-semibold break-words" data-testid={t('question')}>{item.question}</p>
      </div>
    </div>
  )
}

/** One answer: the label stands out, "You get:" and "The catch:" are on their own lines below it. */
export function AnswerText({ option }: { option: QuestionOption }) {
  return (
    <span className="min-w-0 flex-1 space-y-0.5">
      <span className="block text-sm font-medium break-words">{option.label}</span>
      {option.you_get?.trim() && <span className="block text-xs text-muted-foreground"><span className="font-medium text-foreground/80">You get:</span> {sentence(option.you_get)}</span>}
      {option.catch?.trim() && <span className="block text-xs text-muted-foreground"><span className="font-medium text-foreground/80">The catch:</span> {sentence(option.catch)}</span>}
      {!option.you_get?.trim() && !option.catch?.trim() && option.description && <span className="block text-xs text-muted-foreground">{option.description}</span>}
    </span>
  )
}

export function ChangeLine({ item, className, testId }: { item: PlannerQuestion; className?: string; testId?: string }) {
  const line = changeLine(item)
  return line ? <p className={cn('text-xs text-muted-foreground', className)} data-testid={testId}>{line}</p> : null
}

/** The recommendation comes last and apart from the answers, so it can be hidden (#1473). */
export function PickLine({ item, className, testId }: { item: PlannerQuestion; className?: string; testId?: string }) {
  const line = pickLine(item)
  return line ? <p className={cn('text-xs font-medium text-foreground/80', className)} data-testid={testId}>{line}</p> : null
}

/** A read-only question: context, answers, the change line, the pick. For the Inbox, the step view and a finished review. */
export function QuestionCard({ item, number, testId, className }: { item: PlannerQuestion; number?: number; testId?: string; className?: string }) {
  return (
    <div className={cn('space-y-2.5', className)} data-testid={testId}>
      <QuestionContext
        item={item}
        lead={number !== undefined ? <span className="mt-0.5 font-mono text-xs text-muted-foreground tabular-nums" aria-hidden>{number}.</span> : undefined}
      />
      {item.options.length > 0 && (
        <ul className="space-y-1.5" aria-label="Answers">
          {item.options.map((o) => (
            <li key={o.id} className="flex rounded-md bg-muted/50 px-2.5 py-1.5"><AnswerText option={o} /></li>
          ))}
        </ul>
      )}
      <ChangeLine item={item} />
      <PickLine item={item} />
    </div>
  )
}
