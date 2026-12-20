import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'

/** The expected cost of a round and the median run cost of each board. Calls no model. */
export function useSurpriseEstimate() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.surpriseEstimate(repo), queryFn: () => api.surpriseEstimate(repo), staleTime: 60_000 })
}

/** One round (the proposer, then the critic). It only runs when `mutate` is called, which is the click. */
export function useSuggest() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { focus: string; more: boolean }) => api.surpriseSuggest(repo, v),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.surpriseEstimate(repo) }),
  })
}

export function useTakeCard() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { card: string; run: boolean; ideaId?: number }) => api.surpriseTake(repo, v.card, v.ideaId === undefined ? { run: v.run } : { run: v.run, idea_id: v.ideaId }),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.ideas(repo) }),
  })
}

export function useRejectCard() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { card: string; reason: string }) => api.surpriseReject(repo, v.card, v.reason),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.ideas(repo) }),
  })
}
