// The open questions of the brief, answered inline from the first draft: each takes an answer, "Designer decides" (stored as
// "Coder decides", with an optional constraint) or "Skip for now". Finish stays off until every one has an answer or the
// designer's decision (the server's finish gate); "skipped" is a mark of this browser tab only and still counts as open.
import { useState } from 'react'
import { CheckIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { AnswerItem } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useBrief, useSaveAnswers } from './hooks'
import { DESIGNER_LABEL, coderDecides, parseQuestions, setSkipped, skippedQuestions } from './questions'

type Mode = 'open' | 'answered' | 'designer' | 'skipped'

const BADGE: Record<Mode, { label: string; cls: string }> = {
  open: { label: 'Open', cls: 'bg-status-fail/10 text-status-fail-text' },
  answered: { label: 'Answered', cls: 'bg-status-ok/10 text-status-ok-text' },
  designer: { label: DESIGNER_LABEL, cls: 'bg-muted text-muted-foreground' },
  skipped: { label: 'Skipped for now', cls: 'bg-status-fail/10 text-status-fail-text' },
}

function QuestionRow({ index, question, answer, skipped, saving, error, onSave, onSkip }: {
  index: number; question: string; answer: string | null; skipped: boolean; saving: boolean; error?: string | null
  onSave: (a: AnswerItem) => void; onSkip: (skipped: boolean) => void
}) {
  const decided = coderDecides(answer)
  const mode: Mode = decided !== null ? 'designer' : answer !== null ? 'answered' : skipped ? 'skipped' : 'open'
  const [text, setText] = useState(mode === 'answered' ? answer ?? '' : '')
  const [constraint, setConstraint] = useState(decided ?? '')
  const send = (coder: boolean) => onSave({ question, answer: coder ? '' : text.trim(), coder_decides: coder, constraint: coder ? constraint.trim() : '' })
  const badge = BADGE[mode]
  return (
    <li data-testid={`question-${index}`} data-mode={mode} className="space-y-2 rounded-lg border bg-card p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="min-w-0 flex-1 basis-40 break-words text-sm font-medium">{question}</p>
        <span data-testid={`question-badge-${index}`} className={cn('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs', badge.cls)}>
          {mode === 'answered' && <CheckIcon className="size-3" aria-hidden />}{badge.label}
        </span>
      </div>
      {mode === 'designer' ? (
        <Input
          value={constraint} maxLength={1000} placeholder="Optional constraint, e.g. keep it to one screen" aria-label={`Constraint for: ${question}`}
          onChange={(e) => setConstraint(e.target.value)} data-testid={`question-constraint-${index}`} className="max-md:h-11"
        />
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <Input
          value={text} maxLength={2000} placeholder={mode === 'designer' ? 'Or answer it yourself' : 'Your answer'} aria-label={`Answer to: ${question}`}
          onChange={(e) => setText(e.target.value)} data-testid={`question-answer-${index}`} className="min-w-0 flex-1 basis-40 max-md:h-11"
        />
        <Button size="sm" className="max-md:h-11" data-testid={`question-save-${index}`} disabled={!text.trim() || saving || (mode === 'answered' && text.trim() === answer)} onClick={() => send(false)}>
          {saving ? 'Saving…' : 'Save answer'}
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {mode === 'designer' ? (
          <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`question-constraint-save-${index}`} disabled={saving || constraint.trim() === (decided ?? '').trim()} onClick={() => send(true)}>
            Save constraint
          </Button>
        ) : (
          <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`question-coder-${index}`} disabled={saving} onClick={() => { onSkip(false); send(true) }}>
            {DESIGNER_LABEL}
          </Button>
        )}
        {mode === 'open' && <Button size="sm" variant="ghost" className="max-md:h-11" data-testid={`question-skip-${index}`} onClick={() => onSkip(true)}>Skip for now</Button>}
        <p data-testid={`question-note-${index}`} className="min-w-0 flex-1 basis-40 text-xs text-muted-foreground">
          {mode === 'answered' && 'Answered by you. Type another answer to change it.'}
          {mode === 'designer' && 'The designer picks the recommended answer unless you answer before Finish.'}
          {mode === 'skipped' && 'Counted in the Finish checklist. Answer it, or let the designer decide.'}
        </p>
      </div>
      {error && <p role="alert" data-testid={`question-error-${index}`} className="text-sm text-status-fail-text">{error}</p>}
    </li>
  )
}

export function OpenQuestions({ number }: { number: number }) {
  const brief = useBrief(number)
  const save = useSaveAnswers(number)
  const [skipped, setSkippedState] = useState(() => skippedQuestions(number))
  const questions = parseQuestions(brief.data?.markdown ?? '')
  // the one question the last save was for: only its row shows the pending state or the error
  const savedQuestion = save.variables?.answers[0]?.question
  if (!brief.data || !brief.data.markdown.trim() || questions.length === 0) return null
  const left = questions.filter((q) => q.answer === null).length
  const mark = (question: string, on: boolean) => {
    setSkipped(number, question, on)
    setSkippedState(skippedQuestions(number))
  }
  return (
    <section id="open-questions" aria-label="Open questions" data-testid="open-questions" className="scroll-mt-20 space-y-3 rounded-xl border bg-card p-3.5 sm:p-4">
      <div>
        <h2 className="text-sm font-semibold">Questions</h2>
        <p className="text-xs text-muted-foreground" data-testid="open-questions-left">
          {left > 0 ? `${left} unanswered: Finish waits for each one.` : 'All answered.'} Answer inline, up to Finish. The answers go into the brief and the tickets they concern.
        </p>
      </div>
      <ul className="space-y-2">
        {questions.map((q, i) => (
          <QuestionRow
            key={`${q.question}:${q.answer ?? ''}`} index={i} question={q.question} answer={q.answer} skipped={skipped.includes(q.question)}
            saving={save.isPending && savedQuestion === q.question}
            error={savedQuestion === q.question ? (save.error instanceof Error ? save.error.message : save.error ? 'The answer could not be saved.' : null) : null}
            onSave={(a) => { mark(a.question, false); save.mutate({ answers: [a] }) }}
            onSkip={(on) => mark(q.question, on)}
          />
        ))}
      </ul>
    </section>
  )
}
