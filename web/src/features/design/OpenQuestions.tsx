// The open questions of the approved brief: each takes an answer or "Coder decides" (with an optional constraint).
// Finish stays off until every one has one (the server's finish gate); the answers go into the brief and the tickets.
import { useState } from 'react'
import { CheckIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { AnswerItem } from '@/lib/api/types'
import { useBrief, useSaveAnswers } from './hooks'
import { CODER_DECIDES, coderDecides, parseQuestions } from './questions'

function QuestionRow({ index, question, answer, saving, error, onSave }: {
  index: number; question: string; answer: string | null; saving: boolean; error?: string | null; onSave: (a: AnswerItem) => void
}) {
  const decided = coderDecides(answer)
  const [text, setText] = useState(decided === null ? answer ?? '' : '')
  const [coder, setCoder] = useState(decided !== null)
  const [constraint, setConstraint] = useState(decided ?? '')
  const ready = coder || text.trim().length > 0
  const current = answer === null ? null : decided !== null ? { coder: true, value: decided } : { coder: false, value: answer }
  const changed = current === null || current.coder !== coder || current.value !== (coder ? constraint.trim() : text.trim())
  return (
    <li data-testid={`question-${index}`} className="space-y-2 rounded-lg bg-muted/30 p-3">
      <p className="break-words text-sm font-medium">{question}</p>
      <label data-testid={`question-coder-label-${index}`} className="flex min-h-6 items-center gap-2 text-sm max-md:min-h-11">
        <input
          type="checkbox" checked={coder} onChange={(e) => setCoder(e.target.checked)} data-testid={`question-coder-${index}`}
          className="size-4 accent-[var(--brand)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        />
        <span>{CODER_DECIDES}</span>
      </label>
      {coder ? (
        <Input
          value={constraint} maxLength={1000} placeholder="Optional constraint, e.g. keep it to one screen" aria-label={`Constraint for: ${question}`}
          onChange={(e) => setConstraint(e.target.value)} data-testid={`question-constraint-${index}`} className="max-md:h-11"
        />
      ) : (
        <Input
          value={text} maxLength={2000} placeholder="Your answer" aria-label={`Answer to: ${question}`}
          onChange={(e) => setText(e.target.value)} data-testid={`question-answer-${index}`} className="max-md:h-11"
        />
      )}
      <div className="flex items-center gap-3">
        <Button
          size="sm" className="max-md:h-11" data-testid={`question-save-${index}`} disabled={!ready || !changed || saving}
          onClick={() => onSave({ question, answer: coder ? '' : text.trim(), coder_decides: coder, constraint: coder ? constraint.trim() : '' })}
        >
          {saving ? 'Saving…' : 'Save answer'}
        </Button>
        {answer !== null && !changed && (
          <span data-testid={`question-done-${index}`} className="flex items-center gap-1 text-xs text-status-ok-text"><CheckIcon className="size-3.5" aria-hidden /> Answered</span>
        )}
      </div>
      {error && <p role="alert" data-testid={`question-error-${index}`} className="text-sm text-status-fail-text">{error}</p>}
    </li>
  )
}

export function OpenQuestions({ number }: { number: number }) {
  const brief = useBrief(number)
  const save = useSaveAnswers(number)
  const questions = parseQuestions(brief.data?.markdown ?? '')
  // the one question the last save was for: only its row shows the pending state or the error
  const savedQuestion = save.variables?.answers[0]?.question
  if (!brief.data?.approved || questions.length === 0) return null
  const left = questions.filter((q) => q.answer === null).length
  return (
    <section id="open-questions" aria-label="Open questions" data-testid="open-questions" className="scroll-mt-20 space-y-3 rounded-xl border p-4">
      <div>
        <h2 className="text-sm font-medium">Open questions</h2>
        <p className="text-xs text-muted-foreground" data-testid="open-questions-left">
          {left > 0 ? `${left} unanswered: Finish waits for each one.` : 'All answered.'} The answers go into the brief and the tickets they concern.
        </p>
      </div>
      <ul className="space-y-2">
        {questions.map((q, i) => (
          <QuestionRow
            key={`${q.question}:${q.answer ?? ''}`} index={i} question={q.question} answer={q.answer}
            saving={save.isPending && savedQuestion === q.question}
            error={savedQuestion === q.question ? (save.error instanceof Error ? save.error.message : save.error ? 'The answer could not be saved.' : null) : null}
            onSave={(a) => save.mutate({ answers: [a] })}
          />
        ))}
      </ul>
    </section>
  )
}
