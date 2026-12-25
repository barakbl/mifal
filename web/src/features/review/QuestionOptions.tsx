import { useState } from 'react'
import { useAutoFocus } from '@/hooks/use-mobile'
import { CheckIcon, PencilIcon } from 'lucide-react'
import { Textarea } from '@/components/ui/textarea'
import type { PlannerQuestion } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { AnswerText, ChangeLine, isShaped, PickLine } from './QuestionText'

/** The recommended option of a question (the server names it by id or by label), or null. */
export function recommendedOption(q: PlannerQuestion | undefined) {
  if (!q?.recommended) return null
  return q.options.find((o) => o.id === q.recommended || o.label === q.recommended) ?? null
}

/**
 * One question's answer: every option is a full-width tap target (44 px or more) with its description, the recommended
 * one is marked, and "Other" opens a text field. A question without options is a text field from the start.
 * A question with the shape of #1474 has no badge: its answers show "You get" and "The catch", and the change line and
 * the pick come last, after "Other".
 */
export function QuestionOptions({ index, item, answer, onAnswer, disabled, labelledBy }: {
  index: number
  item: PlannerQuestion | undefined
  answer: string
  onAnswer: (answer: string) => void
  disabled?: boolean
  labelledBy: string
}) {
  const autoFocusOk = useAutoFocus()
  const options = item?.options ?? []
  const rec = recommendedOption(item)
  const shaped = isShaped(item)
  const matches = options.some((o) => o.label === answer)
  // typed text that is no option opens the field at once (a saved draft, "Write my own")
  const [other, setOther] = useState(() => answer.trim() !== '' && !matches)
  const showField = options.length === 0 || other || (answer.trim() !== '' && !matches)
  return (
    <div className="space-y-2 pl-0 sm:pl-7" data-testid={`question-${index}`}>
      {options.length > 0 && (
        <div className="flex flex-col gap-2" role="group" aria-labelledby={labelledBy}>
          {options.map((o) => {
            const selected = answer === o.label
            const recommended = rec?.id === o.id
            return (
              <button
                key={o.id}
                type="button"
                aria-pressed={selected}
                disabled={disabled}
                data-testid={`option-${index}-${o.id}`}
                data-recommended={(!shaped && recommended) || undefined}
                onClick={() => { setOther(false); onAnswer(o.label) }}
                className={cn(
                  'flex min-h-11 w-full items-start gap-2.5 rounded-lg px-3 py-2.5 text-left text-sm ring-1 ring-inset outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60',
                  selected ? 'bg-accent ring-2 ring-foreground' : 'bg-card ring-border hover:bg-muted',
                )}
              >
                <span aria-hidden className={cn('mt-0.5 grid size-4 shrink-0 place-items-center rounded-full border', selected ? 'border-foreground bg-foreground text-background' : 'border-input')}>
                  {selected && <CheckIcon className="size-3" />}
                </span>
                {shaped ? <AnswerText option={o} /> : (
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="font-medium break-words">{o.label}</span>
                      {recommended && (
                        <span data-testid={`recommended-${index}`} className="rounded-full bg-brand/10 px-1.5 py-0.5 text-[10px] font-medium text-brand">Recommended</span>
                      )}
                    </span>
                    {o.description && <span className="mt-0.5 block text-xs text-muted-foreground">{o.description}</span>}
                  </span>
                )}
              </button>
            )
          })}
          <button
            type="button"
            aria-pressed={showField}
            disabled={disabled}
            data-testid={`option-${index}-other`}
            onClick={() => {
              // closing the field drops the typed text (it is no option), so the toggle really closes it
              if (showField) { setOther(false); if (!matches) onAnswer('') } else setOther(true)
            }}
            className={cn(
              'flex min-h-11 w-full items-center gap-2.5 rounded-lg px-3 py-2.5 text-left text-sm ring-1 ring-inset outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60',
              showField ? 'bg-accent ring-2 ring-foreground' : 'bg-card ring-border hover:bg-muted',
            )}
          >
            <PencilIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            <span className="font-medium">Other</span>
          </button>
        </div>
      )}
      {showField && (
        <Textarea
          value={matches ? '' : answer}
          onChange={(e) => onAnswer(e.target.value)}
          aria-labelledby={labelledBy}
          placeholder={options.length > 0 ? 'Your own answer' : 'Your answer'}
          disabled={disabled}
          autoFocus={autoFocusOk && (options.length > 0 && other && !matches && answer === '')}
          data-testid={`answer-${index}`}
          className="max-h-64 min-h-16 bg-background md:text-sm"
        />
      )}
      {shaped && item && (
        <div className="space-y-1 pt-1">
          <ChangeLine item={item} testId={`change-${index}`} />
          <PickLine item={item} testId={`pick-${index}`} />
        </div>
      )}
    </div>
  )
}
