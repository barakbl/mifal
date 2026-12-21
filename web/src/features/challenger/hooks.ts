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

/** The fact checks of a repo. While loading, failed or switched off there is no data: a page then shows no badge at all. */
export function useFactChecks(repo: string) {
  return useQuery({ queryKey: qk.factChecks(repo), queryFn: () => api.getFactChecks(repo), refetchInterval: 60_000, retry })
}

/** The notes the Challenger retired by itself in the last 30 days and nobody put back (`GET /challenges/actions?days=30`). */
export function useRetiredByChallenger(repo: string) {
  return useQuery({
    queryKey: qk.challengeActions(repo),
    queryFn: async () => (await api.getChallengeActions(repo, 30)).actions.filter((a) => a.action === 'retire_note' && !a.undone),
    refetchInterval: 60_000,
    retry,
  })
}

/** Take an own action back (a retired note): the notes, the retired lists and the Inbox refetch; a refusal (409) is shown by the caller. */
export function useUndoChallengerAction(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.undoChallengeAction(repo, id),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.brain(repo) })
      void qc.invalidateQueries({ queryKey: qk.challengeActions(repo) })
      void qc.invalidateQueries({ queryKey: qk.attention })
    },
  })
}

/** Undo an applied change: the card refetches on success; a refusal (409: undone already, the note changed) is shown by the caller. */
export function useUndoChallenge(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.undoChallenge(repo, id),
    onSettled: () => { void qc.invalidateQueries({ queryKey: ['repo', repo, 'challenges'] }) },
  })
}
