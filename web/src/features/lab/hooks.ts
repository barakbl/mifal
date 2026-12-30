import { useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { isFeatureOff } from '@/features/challenger/hooks'
import { api, HttpError, qk } from '@/lib/api/client'
import type { LabAsk, LabDecision, LabExperimentDetail } from '@/lib/api/types'
import { dropKept, type DraftBody } from './wizardRules'

/**
 * The Lab's list, read again every 30 s like the Challenger's. `enabled` is true only once the toggle is known to be on, so a Lab
 * that is off (or unknown) is never asked. A failed refetch keeps the data it had.
 */
export function useExperiments(repo: string, enabled: boolean) {
  return useQuery({
    queryKey: qk.labExperiments(repo),
    queryFn: () => api.getLabExperiments(repo),
    refetchInterval: 30_000,
    enabled,
    retry: (n, e) => !isFeatureOff(e) && n < 2,
  })
}

/** The catalog of Lab blocks: what a plan may change and count. It changes only with a new version of mifal, so it is read once. */
export function useLabBlocks(repo: string, enabled = true) {
  return useQuery({
    queryKey: qk.labBlocks(repo),
    queryFn: () => api.getLabBlocks(repo),
    enabled,
    staleTime: 5 * 60_000,
    retry: (n, e) => !isFeatureOff(e) && n < 2,
  })
}

/**
 * One experiment with its plan. Read again every 30 s only while it runs or is paused: a draft or waiting read scans the run records
 * for the estimate, so it is read once, and again when the list says the experiment changed (`listUpdated` is newer than the read).
 * No retry on a 404: there is no such experiment.
 */
/** `fresh`: read it again at mount even when a copy is cached (the wizard must not start from an older draft, #1572). */
export function useExperiment(repo: string, id: string, listUpdated: string | undefined, fresh = false) {
  const numeric = /^\d+$/.test(id)
  const q = useQuery({
    queryKey: qk.labExperiment(repo, Number(id)),
    queryFn: () => api.getLabExperiment(repo, Number(id)),
    enabled: numeric,
    ...(fresh ? { refetchOnMount: 'always' as const } : {}),
    retry: (n, e) => !(e instanceof HttpError && e.status === 404) && !isFeatureOff(e) && n < 2,
    refetchInterval: (query) => (query.state.data?.state === 'running' || query.state.data?.state === 'paused' ? 30_000 : false),
  })
  const stale = !!q.data && !!listUpdated && listUpdated > q.data.updated
  const refetch = q.refetch
  const fetching = q.isFetching
  // the list moved on (a refresh found a newer `updated`): read the experiment again, once per newer stamp
  useStaleRefetch(stale && !fetching, listUpdated, refetch)
  return q
}

function useStaleRefetch(stale: boolean, stamp: string | undefined, refetch: () => unknown) {
  const done = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (!stale || done.current === stamp) return
    done.current = stamp
    void refetch()
  }, [stale, stamp, refetch])
}

/** Move a draft to approval, or approve a waiting experiment. On success the answer is stored and the list is read again; on an error
 *  both are read again, because an approve can fail after it moved the experiment to `stopped`. */
function useMove<V = void>(repo: string, id: number, call: (repo: string, id: number, vars: V) => Promise<LabExperimentDetail>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (vars: V) => call(repo, id, vars),
    onSuccess: (detail) => {
      qc.setQueryData(qk.labExperiment(repo, id), detail)
      void qc.invalidateQueries({ queryKey: qk.labExperiments(repo) })
      void qc.invalidateQueries({ queryKey: qk.attention }) // the Inbox's Lab entry leaves at once (#1424)
    },
    onError: () => {
      void qc.invalidateQueries({ queryKey: qk.labExperiment(repo, id) })
      void qc.invalidateQueries({ queryKey: qk.labExperiments(repo) })
      void qc.invalidateQueries({ queryKey: qk.attention })
    },
  })
}

export const useSubmitExperiment = (repo: string, id: number) => useMove(repo, id, (r, i) => api.submitLabExperiment(r, i))
export const useApproveExperiment = (repo: string, id: number) => useMove(repo, id, (r, i) => api.approveLabExperiment(r, i))
/** Write down the decision once. Like a move, an error reads the experiment again: the save can be refused because it was decided or stopped meanwhile. */
export const useDecideExperiment = (repo: string, id: number) =>
  useMove<{ decision: LabDecision; note: string }>(repo, id, (r, i, body) => api.decideLabExperiment(r, i, body))

/**
 * Both plans of one ticket, asked only when `enabled` (its row is open) and then kept for the session: an ended experiment does not change
 * (#1422, d7). No retry on a 404 or a 409: the ticket is not there, or the experiment has not ended.
 */
export function useTicketPlans(repo: string, id: number, ticket: number, enabled: boolean) {
  return useQuery({
    queryKey: qk.labTicketPlans(repo, id, ticket),
    queryFn: () => api.getLabTicketPlans(repo, id, ticket),
    enabled,
    staleTime: Infinity,
    retry: (n, e) => !(e instanceof HttpError && (e.status === 404 || e.status === 409)) && !isFeatureOff(e) && n < 2,
  })
}

/**
 * Save the wizard's form as a draft: a new one, or a change of draft `editId`. The answer is stored, the list is read again and the kept
 * text goes, in `onSuccess` of the mutation itself, so it also happens when the owner left the page while the request ran. A save is
 * never repeated by itself (d6): the owner presses "Try again".
 */
export function useSaveDraft(repo: string, key: string, editId: number | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: DraftBody) => (editId === null ? api.createLabExperiment(repo, body) : api.editLabExperiment(repo, editId, body)),
    onSuccess: (detail) => {
      qc.setQueryData(qk.labExperiment(repo, detail.id), detail)
      void qc.invalidateQueries({ queryKey: qk.labExperiments(repo) })
      dropKept(key)
    },
  })
}

/** Stop the experiment with the owner's reason. Like a move: the answer is stored and the list read again; an error reads both again,
 *  because the experiment may have ended or been stopped meanwhile. */
export function useStopExperiment(repo: string, id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (reason: string) => api.stopLabExperiment(repo, id, reason),
    onSuccess: (detail) => {
      qc.setQueryData(qk.labExperiment(repo, id), detail)
      void qc.invalidateQueries({ queryKey: qk.labExperiments(repo) })
    },
    onError: () => {
      void qc.invalidateQueries({ queryKey: qk.labExperiment(repo, id) })
      void qc.invalidateQueries({ queryKey: qk.labExperiments(repo) })
    },
  })
}

/**
 * "New version with a larger budget" (R65): a new draft with the plan of this experiment, which stays paused. A replication has no
 * versions: it gets a new replication of the same original with the same budget. Nothing is spent; the owner raises the budget in the
 * form and signs again.
 */
export function useLargerBudget(repo: string, e: Pick<LabExperimentDetail, 'id' | 'replicates' | 'budget_usd'>) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => (e.replicates != null ? api.createLabExperiment(repo, { replicates: e.replicates, budget_usd: e.budget_usd }) : api.newVersionLabExperiment(repo, e.id)),
    onSuccess: (draft) => {
      qc.setQueryData(qk.labExperiment(repo, draft.id), draft)
      void qc.invalidateQueries({ queryKey: qk.labExperiments(repo) })
    },
  })
}

/** The poll of a question to the Lab (#1462): every 1.5 s until it ends. A network error does not stop it; a 404 does (mifal was restarted and forgot the question). */
export const ASK_POLL_MS = 1500
export function useAsk(repo: string, id: string | null) {
  return useQuery({
    queryKey: qk.labAsk(repo, id ?? ''),
    queryFn: () => api.getLabAsk(repo, id!),
    enabled: id !== null,
    retry: (n, e) => !(e instanceof HttpError && e.status === 404) && !isFeatureOff(e) && n < 2,
    refetchInterval: (query) => {
      const state = query.state.data?.state
      if (state && state !== 'running') return false
      const e = query.state.error
      return e instanceof HttpError && (e.status === 404 || isFeatureOff(e)) ? false : ASK_POLL_MS
    },
  })
}

/** Start a question. The answer (state `running`) is stored under its id, so the poll starts with it. */
export function useStartAsk(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (question: string) => api.askLab(repo, question),
    onSuccess: (ask: LabAsk) => qc.setQueryData(qk.labAsk(repo, ask.id), ask),
  })
}

export function useCancelAsk(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.cancelLabAsk(repo, id),
    onSuccess: (ask: LabAsk) => qc.setQueryData(qk.labAsk(repo, ask.id), ask),
  })
}
