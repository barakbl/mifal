import { useState } from 'react'
import { SendIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { ChatQuestion } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** The answers as one user message: "Question: answer" per line. */
export function answersText(questions: ChatQuestion[], picks: Record<string, string>): string {
  return questions
    .filter((q) => picks[q.id])
    .map((q) => `${q.question} ${q.options.find((o) => o.id === picks[q.id])?.label ?? ''}`.trim())
    .join('\n')
}

/** The index of the reply that carries the live question cards: the last answer that is not an error. After a failed
 *  turn the cards come back (with the picks kept) so the person can send again. */
export function lastAnswerIndex(items: { role: string; error?: boolean }[]): number {
  for (let i = items.length - 1; i >= 0; i--) if (items[i].role === 'assistant' && !items[i].error) return i
  return -1
}

/** A skill's questions as selectable cards; "Send answers" sends the picks as the next message. */
export function QuestionCards({ questions, onSend, disabled }: { questions: ChatQuestion[]; onSend: (text: string) => unknown; disabled?: boolean }) {
  const [picks, setPicks] = useState<Record<string, string>>({})
  if (questions.length === 0) return null
  const locked = Boolean(disabled)
  const count = Object.keys(picks).length
  return (
    <div className="w-full max-w-[92%] space-y-2" data-testid="question-cards">
      {questions.map((q) => (
        <fieldset key={q.id} className="rounded-xl border bg-card p-3 text-sm shadow-xs" data-testid={`question-${q.id}`} disabled={locked}>
          <legend className="px-1 font-medium">{q.question}</legend>
          <div className="mt-1 flex flex-col gap-1.5" role="group" aria-label={q.question}>
            {q.options.map((o) => {
              const on = picks[q.id] === o.id
              return (
                <button
                  key={o.id} type="button" aria-pressed={on} disabled={locked}
                  onClick={() => setPicks((cur) => ({ ...cur, [q.id]: o.id }))}
                  className={cn(
                    'min-h-9 rounded-lg border px-3 outline-none focus-visible:ring-2 focus-visible:ring-ring py-1.5 text-left transition-colors max-md:min-h-11',
                    on ? 'border-primary bg-primary/10' : 'hover:bg-muted', locked && 'opacity-70',
                  )}
                >
                  {o.label}
                </button>
              )
            })}
          </div>
        </fieldset>
      ))}
      <Button
        type="button" size="sm" disabled={locked || count === 0} data-testid="question-send" className="max-md:min-h-11"
        onClick={() => onSend(answersText(questions, picks))}
      >
        <SendIcon /> Send answers
      </Button>
    </div>
  )
}
