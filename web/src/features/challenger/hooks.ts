import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'
import { api, HttpError, qk } from '@/lib/api/client'
import type { ChallengeLookRequest, ChallengeTarget } from '@/lib/api/types'
import { draftOf } from './lib'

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

const all = (repo: string) => ['repo', repo, 'challenges'] as const

/** One card in full. Polls every 5 s while a look or a fact check can still change it (`testing`). */
export function useChallenge(repo: string, id: number) {
  return useQuery({
    queryKey: qk.challenge(repo, id), queryFn: () => api.getChallenge(repo, id), retry,
    refetchInterval: (q) => (q.state.data?.state === 'testing' ? 5_000 : false),
  })
}

export function useFactCheck(repo: string, id: number | null) {
  return useQuery({
    queryKey: qk.factCheck(repo, id ?? 0), queryFn: () => api.getFactCheck(repo, id as number), enabled: id != null, retry,
  })
}

export function useRunFactCheck(repo: string, id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.runFactCheck(repo, id),
    onSuccess: (d) => { qc.setQueryData(qk.factCheck(repo, id), d) },
  })
}

/** The owner's answer to a waiting fact check: Allow and run, or Deny. */
export function useAnswerFactCheck(repo: string, id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (allow: boolean) => (allow ? api.approveFactCheck(repo, id) : api.denyFactCheck(repo, id)),
    onSuccess: (d) => { qc.setQueryData(qk.factCheck(repo, id), d) },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: all(repo) })
      void qc.invalidateQueries({ queryKey: qk.attention })
    },
  })
}

export function useAcceptChallenge(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.acceptChallenge(repo, id),
    onSettled: () => { void qc.invalidateQueries({ queryKey: all(repo) }) },
  })
}

export function useDismissChallenge(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { id: number; reason: string }) => api.dismissChallenge(repo, v.id, v.reason),
    onSettled: () => { void qc.invalidateQueries({ queryKey: all(repo) }) },
  })
}

/** The one click that files a ticket: check the card again (#1447), create the issue from the fresh text, then link it to
 *  the card. A claim that no longer holds stops here with 409 `claim_gone` and nothing is filed. A retry after an issue was
 *  made only links it. Nothing calls this on its own. */
export function useCreateTicketFromDraft(repo: string) {
  const qc = useQueryClient()
  const made = useRef(new Map<number, number>()) // card -> issue made but not linked yet: a Retry must not file it twice
  return useMutation({
    mutationFn: async (v: { id: number; title: string; body: string }) => {
      let number = made.current.get(v.id)
      if (number == null) {
        const fresh = await api.checkChallenge(repo, v.id)
        const draft = fresh.proposal_kind === 'ticket_draft' ? draftOf(fresh) : v
        number = (await api.createIssue(repo, { title: draft.title, body: draft.body, start: false })).number
        made.current.set(v.id, number)
      }
      await api.linkChallengeTicket(repo, v.id, number)
      made.current.delete(v.id)
      return { number }
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: all(repo) })
      void qc.invalidateQueries({ queryKey: qk.attention }) // a card may have closed itself
    },
  })
}

/** Allow or deny one request of a look. The last answer may start a second look, so the card and the Inbox are read again. */
export function useAnswerRequest(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { id: number; requestId: number; answer: 'allow' | 'deny' }) => api.answerChallengeRequest(repo, v.id, v.requestId, v.answer),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: all(repo) })
      void qc.invalidateQueries({ queryKey: qk.attention })
    },
  })
}

export function useRetrySecondLook(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.retryChallengeSecondLook(repo, id),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: all(repo) })
      void qc.invalidateQueries({ queryKey: qk.attention })
    },
  })
}

export function useLook(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: ChallengeLookRequest) => api.challengeLook(repo, body),
    onSettled: () => { void qc.invalidateQueries({ queryKey: all(repo) }) },
  })
}

export function useRulings(repo: string, withRevoked: boolean) {
  return useQuery({ queryKey: qk.rulings(repo, withRevoked), queryFn: () => api.getRulings(repo, withRevoked), retry })
}

export function useRevokeRuling(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.revokeRuling(repo, id),
    onSettled: () => { void qc.invalidateQueries({ queryKey: all(repo) }) },
  })
}
