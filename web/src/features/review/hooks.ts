import { useCallback } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type { AnswerReviewRequest, CloseReviewRequest } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** Refresh everything an answer / close / return-to-backlog can change: boards, workflow counts, runs, the issue. */
export function useInvalidateReview(number: number, ticket: string, seq: number) {
  const qc = useQueryClient()
  const repo = useRepoId()
  return useCallback(() => {
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] }) // boards
    void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
    void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
    void qc.invalidateQueries({ queryKey: qk.run(repo, ticket, seq) }) // the run and its steps
    void qc.invalidateQueries({ queryKey: qk.issue(repo, number) })
  }, [qc, repo, number, ticket, seq])
}

export const isNotWaiting = (e: unknown) => e instanceof HttpError && e.status === 409

export type ReviewResult = 'sent' | 'closed' | 'stale' | 'error'

/** Answer / close / return-to-backlog mutations for one waiting run. Each resolves to what happened. */
export function useReviewActions(number: number, ticket: string, seq: number) {
  const repo = useRepoId()
  const invalidate = useInvalidateReview(number, ticket, seq)

  const fail = useCallback((e: unknown, title: string): ReviewResult => {
    if (isNotWaiting(e)) {
      toast.info('Already answered', { description: `#${number} is no longer waiting for an answer.` })
      invalidate()
      return 'stale'
    }
    toast.error(title, { description: e instanceof Error ? e.message : undefined })
    return 'error'
  }, [invalidate, number])

  const answer = useMutation({
    mutationFn: async (body: AnswerReviewRequest): Promise<ReviewResult> => {
      try {
        await api.answerReview(repo, number, body)
        toast.success(`Answer sent. #${number} is resuming.`)
        invalidate()
        return 'sent'
      } catch (e) { return fail(e, 'Could not send your answer') }
    },
  })
  const close = useMutation({
    mutationFn: async (body: CloseReviewRequest): Promise<ReviewResult> => {
      try {
        await api.closeReview(repo, number, body)
        toast.success(`Closed #${number}: nothing to do`)
        invalidate()
        return 'closed'
      } catch (e) { return fail(e, 'Could not close the issue') }
    },
  })
  const backlog = useMutation({
    mutationFn: async (): Promise<ReviewResult> => {
      try {
        await api.moveIssue(repo, number, { to: 'backlog' })
        toast.success(`#${number} is back in the backlog`)
        invalidate()
        return 'closed'
      } catch (e) { return fail(e, 'Could not return the issue to the backlog') }
    },
  })
  return { answer, close, backlog, busy: answer.isPending || close.isPending || backlog.isPending }
}
