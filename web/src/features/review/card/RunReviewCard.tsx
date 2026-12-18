import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { useAttention } from '@/features/inbox/useAttention'
import { api, qk } from '@/lib/api/client'
import { useInvalidateReview, type ReviewResult } from '../hooks'
import { ReviewCard, type SendBackBody } from './ReviewCard'

/**
 * The review card on the run page (#1067): the manager's item for this ticket, when it has one. Without one nothing is
 * shown and the plain form below stays the whole review (no decision yet).
 */
export function RunReviewCard({ repo, number, ticket, seq, onSend, onApplied }: {
  repo: string
  number: number
  ticket: string
  seq: number
  onSend: (body: SendBackBody) => Promise<void>
  onApplied: (r: ReviewResult) => void
}) {
  const attention = useAttention()
  const qc = useQueryClient()
  const invalidate = useInvalidateReview(number, ticket, seq)
  const [pending, setPending] = useState<number | null>(null)
  const item = attention.data?.items.find((i) => i.kind === 'manager' && i.repo === repo && i.issue_number === number && (i.options ?? []).length > 0)
  if (!item) return null
  const apply = async (index: number) => {
    if (!item.problem_key || pending != null) return
    setPending(index)
    try {
      const res = await api.applyManagerOption(item.repo, item.problem_key, index)
      toast.success(res.message || 'Done')
      void qc.invalidateQueries({ queryKey: qk.attention })
      invalidate()
      onApplied('sent')
    } catch (e) {
      toast.error('Could not apply the option', { description: e instanceof Error ? e.message : undefined })
    } finally {
      setPending(null)
    }
  }
  return (
    <section aria-label="The manager's suggestion" data-testid="run-review-card" className="rounded-xl border bg-card p-3 shadow-[var(--shadow-card)] sm:p-4">
      <ReviewCard item={item} pending={pending != null} pendingOption={pending} onOption={(i) => void apply(i)} onSend={onSend} />
    </section>
  )
}
