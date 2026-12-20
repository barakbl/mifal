import { Input } from '@/components/ui/input'
import type { IdeaQuestionChoice, IdeaTriageQuestion } from '@/lib/api/types'
import { cn } from '@/lib/utils'

const CHOICES: { id: Exclude<IdeaQuestionChoice, 'drop'>; label: string; hint: string }[] = [
  { id: 'answer', label: 'Answer', hint: 'Written under ## Answers; the Coder treats it as decided.' },
  { id: 'ask', label: 'Ask me when it runs', hint: 'Stays under ## Open questions; the run asks you.' },
  { id: 'coder', label: 'Coder decides', hint: 'The Coder picks; you can add a constraint.' },
]

/** One open question with its three choices (and Drop). The issue text never settles it: only Answer writes an answer. */
export function QuestionCard({ q, index, onChange }: { q: IdeaTriageQuestion; index: number; onChange: (next: IdeaTriageQuestion) => void }) {
  const dropped = q.choice === 'drop'
  const hint = CHOICES.find((c) => c.id === q.choice)?.hint
  return (
    <li data-testid="triage-question" data-choice={q.choice} className="flex flex-col gap-2 rounded-xl border p-3">
      <p className={cn('text-sm font-medium', dropped && 'text-muted-foreground line-through')}>{q.text}</p>
      {dropped ? (
        <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          Left out of the issue (the brief keeps it).
          <button type="button" className="inline-flex min-h-11 items-center font-medium text-foreground underline underline-offset-2 md:min-h-8" onClick={() => onChange({ ...q, choice: 'ask' })}>Put it back</button>
        </p>
      ) : (
        <>
          <div role="radiogroup" aria-label={`How to handle question ${index + 1}`} className="flex flex-wrap gap-1.5">
            {CHOICES.map((c) => (
              <button
                key={c.id}
                type="button"
                role="radio"
                aria-checked={q.choice === c.id}
                onClick={() => onChange({ ...q, choice: c.id })}
                className={cn(
                  'min-h-11 rounded-lg border px-3 text-sm md:min-h-9',
                  q.choice === c.id ? 'border-primary bg-primary text-primary-foreground' : 'bg-background hover:bg-muted',
                )}
              >
                {c.label}
              </button>
            ))}
          </div>
          {q.choice === 'answer' && (
            <Input aria-label={`Answer to: ${q.text}`} value={q.answer} maxLength={2000} placeholder="Your answer" className="h-11 text-base md:h-9 md:text-sm" onChange={(e) => onChange({ ...q, answer: e.target.value })} />
          )}
          {q.choice === 'coder' && (
            <Input aria-label={`Constraint for: ${q.text}`} value={q.constraint} maxLength={1000} placeholder="Optional constraint, e.g. keep it under 30 days" className="h-11 text-base md:h-9 md:text-sm" onChange={(e) => onChange({ ...q, constraint: e.target.value })} />
          )}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-muted-foreground">{hint}</p>
            <button type="button" className="inline-flex min-h-11 items-center text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground md:min-h-8" onClick={() => onChange({ ...q, choice: 'drop' })}>Drop this question</button>
          </div>
        </>
      )}
    </li>
  )
}
