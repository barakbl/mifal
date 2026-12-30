// The open questions of the brief, answered inline from the first draft. A question takes an answer, "Designer decides" (the
// designer answers it in a build: what the demo does) or "Coder decides" (the build ticket leaves it to the coder; not for a
// dialog or a window: that is a design choice). Finish stays off until every one is settled; "skipped" is a mark of this
// browser tab only and still counts as open. The owner can correct the designer's answer; it then overrides the demo (#1501).
import { useState } from 'react'
import { CheckIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { DisabledReason } from '@/components/hint'
import type { AnswerItem } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useBrief, useSaveAnswers } from './hooks'
import { DESIGNER_LABEL, coderDecides, decidedBody, designerDecides, parseQuestions, setSkipped, skippedQuestions, type QuestionKind } from './questions'

/** `all`: every question (the brief step); `finish`: the ones that wait for the owner; `refine`: those and the designer's answers. */
export type QuestionFilter = 'all' | 'finish' | 'refine'

type Mode = 'open' | 'skipped' | 'pending' | 'designer' | 'corrected' | 'coder' | 'surface' | 'answered'

const BADGE: Record<Mode, { label: string; cls: string }> = {
  open: { label: 'Open', cls: 'bg-status-fail/10 text-status-fail-text' },
  skipped: { label: 'Skipped for now', cls: 'bg-status-fail/10 text-status-fail-text' },
  pending: { label: 'Waiting for the designer', cls: 'bg-muted text-muted-foreground' },
  designer: { label: 'Designer decided', cls: 'bg-status-ok/10 text-status-ok-text' },
  corrected: { label: 'Corrected by you', cls: 'bg-status-ok/10 text-status-ok-text' },
  coder: { label: 'Coder decides', cls: 'bg-muted text-muted-foreground' },
  surface: { label: 'Needs your answer', cls: 'bg-status-fail/10 text-status-fail-text' },
  answered: { label: 'Answered', cls: 'bg-status-ok/10 text-status-ok-text' },
}

const LATER_REASON = 'The designer answers only in a build or when you apply a change. Answer it yourself, or apply a change first.'
const SURFACE_REASON = 'A dialog or a window is a design choice: answer it, or leave it to the designer.'
const SURFACE_REASON_LATER = 'A dialog or a window is a design choice: answer it.'

function QuestionRow({ index, question, answer, kind, isSurface, hasUi, built, suggestion, skipped, saving, error, onSave, onSkip }: {
  index: number; question: string; answer: string | null; kind: QuestionKind; isSurface: boolean; hasUi: boolean; built: boolean; suggestion: string
  skipped: boolean; saving: boolean; error?: string | null
  onSave: (a: AnswerItem) => void; onSkip: (skipped: boolean) => void
}) {
  const mode: Mode = kind === 'coder' ? (isSurface ? 'surface' : 'coder') : kind === 'owner' ? 'answered' : kind === 'open' ? (skipped ? 'skipped' : 'open') : kind
  const stored = kind === 'designer' || kind === 'corrected' ? decidedBody(answer ?? '') : kind === 'owner' ? answer ?? '' : ''
  const waiting = designerDecides(answer)
  const coder = coderDecides(answer)
  const textBase = stored || (mode === 'surface' ? suggestion : '')
  const constraintBase = waiting ?? coder ?? ''
  const [text, setText] = useState(textBase)
  const [constraint, setConstraint] = useState(constraintBase)
  // The row keeps its place when an answer is saved (its key is the question), so what the other field holds stays. A field
  // follows the saved value only while it still equals the last saved one: what was typed is never replaced.
  const [base, setBase] = useState({ text: textBase, constraint: constraintBase })
  if (base.text !== textBase || base.constraint !== constraintBase) {
    if (text === base.text) setText(textBase)
    if (constraint === base.constraint) setConstraint(constraintBase)
    setBase({ text: textBase, constraint: constraintBase })
  }
  const send = (who: 'coder' | 'designer' | 'text') => onSave({
    question, answer: who === 'text' ? text.trim() : '', coder_decides: who === 'coder', designer_decides: who === 'designer',
    constraint: who === 'text' ? '' : constraint.trim(),
  })
  const badge = BADGE[mode]
  // an old "Coder decides" dialog question on a built design: the designer is asked only at the next Apply, so with no stored answer the button waits
  const later = built && !suggestion && mode === 'surface'
  const hasConstraint = mode === 'pending' || mode === 'coder'
  const unchanged = text.trim() === stored.trim() && (stored !== '' || mode !== 'surface' || text.trim() === '')
  return (
    <li data-testid={`question-${index}`} data-mode={mode} className="space-y-2 rounded-lg border bg-card p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="min-w-0 flex-1 basis-40 break-words text-sm font-medium">{question}</p>
        <span data-testid={`question-badge-${index}`} className={cn('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs', badge.cls)}>
          {(mode === 'answered' || mode === 'designer' || mode === 'corrected') && <CheckIcon className="size-3" aria-hidden />}{badge.label}
        </span>
      </div>
      {hasConstraint && (
        <Input
          value={constraint} maxLength={1000} placeholder="Optional constraint, e.g. keep it to one screen" aria-label={`Constraint for: ${question}`}
          onChange={(e) => setConstraint(e.target.value)} data-testid={`question-constraint-${index}`} className="max-md:h-11"
        />
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Input
          value={text} maxLength={2000} aria-label={`Answer to: ${question}`}
          placeholder={mode === 'designer' || mode === 'corrected' ? 'Change the answer' : hasConstraint ? 'Or answer it yourself' : 'Your answer'}
          onChange={(e) => setText(e.target.value)} data-testid={`question-answer-${index}`} className="min-w-0 flex-1 basis-40 max-md:h-11"
        />
        <Button size="sm" className="max-md:h-11" data-testid={`question-save-${index}`} disabled={!text.trim() || saving || unchanged} onClick={() => send('text')}>
          {saving ? 'Saving…' : mode === 'designer' || mode === 'corrected' ? 'Save correction' : 'Save answer'}
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {mode === 'pending' && (
          <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`question-constraint-save-${index}`} disabled={saving || constraint.trim() === (waiting ?? '').trim()} onClick={() => send('designer')}>
            Save constraint
          </Button>
        )}
        {mode === 'coder' && (
          <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`question-constraint-save-${index}`} disabled={saving || constraint.trim() === (coder ?? '').trim()} onClick={() => send('coder')}>
            Save constraint
          </Button>
        )}
        {mode !== 'pending' && hasUi && (mode === 'open' || mode === 'skipped' || mode === 'surface' || mode === 'coder') && (
          <DisabledReason reason={later ? LATER_REASON : null}>
            <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`question-designer-${index}`} disabled={saving || later} onClick={() => { onSkip(false); send('designer') }}>
              {DESIGNER_LABEL}
            </Button>
          </DisabledReason>
        )}
        {mode !== 'coder' && mode !== 'designer' && mode !== 'corrected' && mode !== 'answered' && (
          <DisabledReason reason={isSurface ? (later ? SURFACE_REASON_LATER : SURFACE_REASON) : null}>
            <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`question-coder-${index}`} disabled={saving || isSurface} onClick={() => { onSkip(false); send('coder') }}>
              Coder decides
            </Button>
          </DisabledReason>
        )}
        {(mode === 'open') && <Button size="sm" variant="ghost" className="max-md:h-11" data-testid={`question-skip-${index}`} onClick={() => onSkip(true)}>Skip for now</Button>}
        <p data-testid={`question-note-${index}`} className="min-w-0 flex-1 basis-40 text-xs text-muted-foreground">
          {mode === 'answered' && 'Answered by you. Type another answer to change it.'}
          {mode === 'pending' && 'The designer answers it in the next build or change you apply: what the demo does. You can answer it yourself before then.'}
          {mode === 'designer' && 'What the demo does. Change it, and your words override the demo in the build tickets.'}
          {mode === 'corrected' && 'Your correction overrides what the demo and its screenshots show.'}
          {mode === 'coder' && 'The build ticket leaves it to the coder, within the constraint.'}
          {mode === 'surface' && 'A dialog or a window is a design choice, not the coder’s. Answer it' + (suggestion ? ' (the designer’s answer is filled in), or leave it to the designer.' : built ? '.' : ', or leave it to the designer.')}
          {mode === 'skipped' && 'Counted in the Finish checklist. Answer it, or let the designer decide.'}
        </p>
      </div>
      {error && <p role="alert" data-testid={`question-error-${index}`} className="text-sm text-status-fail-text">{error}</p>}
    </li>
  )
}

/** `optionStands`: a built option is picked (or the only one): only then do the designer's answers stand in the brief. */
export function OpenQuestions({ number, filter = 'all', id = 'open-questions', optionStands = false }: { number: number; filter?: QuestionFilter; id?: string; optionStands?: boolean }) {
  const brief = useBrief(number)
  const save = useSaveAnswers(number)
  const [skipped, setSkippedState] = useState(() => skippedQuestions(number))
  const all = parseQuestions(brief.data?.markdown ?? '')
  const surface = brief.data?.surface_questions ?? []
  const hasUi = brief.data?.has_ui !== false
  const built = optionStands
  // a question waits for the owner when it is open, a surface question left to the coder, or left to the designer who did not answer
  const waits = (q: (typeof all)[number]) =>
    q.kind === 'open' || (q.kind === 'coder' && surface.includes(q.question)) || (q.kind === 'pending' && (built || !hasUi))
  const questions = filter === 'all' ? all : filter === 'finish' ? all.filter(waits) : all.filter((q) => waits(q) || ['pending', 'designer', 'corrected'].includes(q.kind))
  // the one question the last save was for: only its row shows the pending state or the error
  const savedQuestion = save.variables?.answers[0]?.question
  if (!brief.data || !brief.data.markdown.trim() || questions.length === 0) return null
  const left = all.filter(waits).length
  const mark = (question: string, on: boolean) => {
    setSkipped(number, question, on)
    setSkippedState(skippedQuestions(number))
  }
  return (
    <section id={id} aria-label="Open questions" data-testid={id} className="scroll-mt-20 space-y-3 rounded-xl border bg-card p-3.5 sm:p-4">
      <div>
        <h2 className="text-sm font-semibold">Questions</h2>
        <p className="text-xs text-muted-foreground" data-testid={`${id}-left`}>
          {left > 0 ? `${left} need${left === 1 ? 's' : ''} your answer: Finish waits for each one.` : 'Nothing needs your answer.'}
          {filter === 'finish' ? '' : ' Answer inline, up to Finish. The answers go into the brief and the tickets they concern.'}
        </p>
      </div>
      <ul className="space-y-2">
        {questions.map((q) => (
          <QuestionRow
            key={q.question} index={all.indexOf(q)} question={q.question} answer={q.answer} kind={q.kind}
            isSurface={surface.includes(q.question)} hasUi={hasUi} built={built} suggestion={brief.data?.designer_answers?.[q.question] ?? ''}
            skipped={skipped.includes(q.question)}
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
