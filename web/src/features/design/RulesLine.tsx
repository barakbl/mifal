// What the review did with the product's documents (#1414): the rules were checked against them, or it says they were not.
import { CheckCircle2Icon, TriangleAlertIcon } from 'lucide-react'
import type { ReviewInfo } from '@/lib/api/types'

export function RulesLine({ review }: { review: ReviewInfo }) {
  const rules = review.rules ?? ''
  if (rules === '') return null
  const left = review.documents_left_out ?? []
  const read = review.documents ?? []
  const unread = review.documents_unread ?? []
  const checked = rules === 'checked'
  return (
    <div data-testid="review-rules" data-rules={rules} className="space-y-1 break-words text-xs [overflow-wrap:anywhere]">
      <p className={`flex items-start gap-2 font-medium ${checked ? 'text-status-ok-text' : 'text-status-warn-text'}`}>
        {checked ? <CheckCircle2Icon className="mt-0.5 size-4 shrink-0" aria-hidden /> : <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />}
        <span data-testid="review-rules-text">
          {checked ? `Rules checked against ${read.join(', ')}.`
            : rules === 'unread' ? `The rules were not checked: no reviewer opened ${unread.join(', ')}.`
              : left.length > 0 ? 'The rules were not checked: none of the named documents could be read.'
                : 'The rules were not checked: the brief and the design issue name no document.'}
        </span>
      </p>
      {checked && unread.length > 0 && <p data-testid="review-rules-unread" className="text-muted-foreground">Not opened: {unread.join(', ')}</p>}
      {left.length > 0 && (
        <p data-testid="review-rules-left-out" className="text-muted-foreground">
          Left out: {left.map((d) => `${d.path} (${d.reason})`).join(', ')}
        </p>
      )}
    </div>
  )
}
