import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, HttpError, qk } from '@/lib/api/client'
import type { ChallengeTarget } from '@/lib/api/types'

/** The API answers 404 `feature_off` while the toggle is off; that is a state of the page, not an error. */
export const isFeatureOff = (e: unknown): boolean =>
  e instanceof HttpError && e.status === 404 && (e.body as { reason?: string } | undefined)?.reason === 'feature_off'

const retry = (n: number, e: unknown) => !isFeatureOff(e) && n < 2

export function useChallenges(repo: string, target?: ChallengeTarget) {
  return useQuery({ queryKey: qk.challenges(repo, { target }), queryFn: () => api.getChallenges(repo, { target }), refetchInterval: 30_000, retry })
}

export function useChallengeBudget(repo: string, enabled = true) {
  return useQuery({ queryKey: qk.challengeBudgetFull(repo), queryFn: () => api.getChallengeBudgetFull(repo), refetchInterval: 30_000, enabled, retry })
}

export function useChallengeLastLook(repo: string, enabled = true) {
  return useQuery({ queryKey: qk.challengeLastLook(repo), queryFn: () => api.getChallengeLastLook(repo), refetchInterval: 60_000, enabled, retry })
}

export function useChallengeDropped(repo: string, enabled = true) {
  return useQuery({ queryKey: qk.challengeDropped(repo), queryFn: () => api.getChallengeDropped(repo), refetchInterval: 60_000, enabled, retry })
}

/** Undo an applied change: the card refetches on success; a refusal (409: undone already, the note changed) is shown by the caller. */
export function useUndoChallenge(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.undoChallenge(repo, id),
    onSettled: () => { void qc.invalidateQueries({ queryKey: ['repo', repo, 'challenges'] }) },
  })
}
