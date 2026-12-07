import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type { SaveBriefRequest, StudioState } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** The studio of issue `number`: stage, budget, jobs and demo options. Polled while the run is parked (jobs end by themselves). */
export function useDesign(number: number, enabled = true) {
  const repo = useRepoId()
  return useQuery<StudioState>({
    queryKey: qk.design(repo, number),
    queryFn: () => api.getDesign(repo, number),
    enabled: enabled && Number.isInteger(number) && number > 0,
    refetchInterval: (q) => (q.state.data?.status === 'waiting' ? 5_000 : false),
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
}

/** Raise the run budget; the studio state in the cache is replaced by the answer. */
export function useRaiseBudget(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (usd: number) => api.raiseDesignBudget(repo, number, usd),
    onSuccess: (state) => {
      qc.setQueryData(qk.design(repo, number), state)
      toast.success(`Run budget raised to $${state.budget_usd.toFixed(2)}`)
    },
  })
}

/** "Close design": ends the parked run creating nothing (the issue is closed). */
export function useCloseDesign(number: number, onClosed: () => void) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.closeReview(repo, number, { note: 'Design closed from mifal: nothing was created' }),
    onSuccess: () => {
      toast.success(`Design closed: #${number} ended, nothing was created`)
      void qc.invalidateQueries({ queryKey: ['repo', repo] })
      onClosed()
    },
    onError: (e) => toast.error('Could not close the design', { description: e instanceof Error ? e.message : undefined }),
  })
}

/** The approved Design brief of issue `number` (empty markdown until the first approval). */
export function useBrief(number: number, enabled = true) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.designBrief(repo, number),
    queryFn: () => api.getDesignBrief(repo, number),
    enabled: enabled && Number.isInteger(number) && number > 0,
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
}

/** The design issue's title and body: the input of the feature grill. */
export function useDesignIssue(number: number, enabled = true) {
  const repo = useRepoId()
  return useQuery({
    queryKey: ['repo', repo, 'issue-detail', number] as const,
    queryFn: () => api.getIssue(repo, number),
    enabled: enabled && Number.isInteger(number) && number > 0,
  })
}

/** Approve the brief: saved in the run and posted on the issue; the studio and brief caches are refreshed. */
export function useSaveBrief(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SaveBriefRequest) => api.saveDesignBrief(repo, number, body),
    onSuccess: (state) => {
      qc.setQueryData(qk.designBrief(repo, number), state)
      void qc.invalidateQueries({ queryKey: qk.design(repo, number) })
    },
  })
}
