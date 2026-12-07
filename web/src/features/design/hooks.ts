import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type { BriefState, SaveBriefRequest, StudioState } from '@/lib/api/types'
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

/** The Design brief of the parked run (markdown with fixed sections). */
export function useBrief(number: number, enabled = true) {
  const repo = useRepoId()
  return useQuery<BriefState>({
    queryKey: qk.brief(repo, number),
    queryFn: () => api.getBrief(repo, number),
    enabled: enabled && Number.isInteger(number) && number > 0,
  })
}

export function useSaveBrief(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SaveBriefRequest) => api.saveBrief(repo, number, body),
    onSuccess: (state) => qc.setQueryData(qk.brief(repo, number), state),
    onError: (e) => toast.error('Could not save the brief', { description: e instanceof Error ? e.message : undefined }),
  })
}

/** "Approve brief": saves design/brief.md and posts (or updates) the comment on the issue. */
export function useApproveBrief(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SaveBriefRequest) => api.approveBrief(repo, number, body),
    onSuccess: (state) => {
      qc.setQueryData(qk.brief(repo, number), state)
      toast.success('Brief approved and posted on the issue')
    },
    onError: (e) => toast.error('Could not approve the brief', { description: e instanceof Error ? e.message : undefined }),
  })
}
