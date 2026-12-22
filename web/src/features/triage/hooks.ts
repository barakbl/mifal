import { useLocation, useSearchParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import { useRepos } from '@/lib/repo'
import { parseFilters } from './lib'
import type { Autonomy, BulkApplyResult, CloseRequest, TriageFilters, UndoBatchResult } from '@/lib/api/types'

/** THE triage list: the page, the Recently triaged screen, the nav counts and the board entry read it. `['triage']` is the
 * prefix every filter variant is invalidated by (the `triage` server event). */
export function useTriage(filters: TriageFilters = {}) {
  return useQuery({ queryKey: qk.triageList(filters), queryFn: () => api.getTriage(filters), refetchOnWindowFocus: true })
}

/** Repo id -> display name (the id while repos load). */
export function useRepoName(): (id: string) => string {
  const { data } = useRepos()
  return (id) => data?.repos.find((r) => r.id === id)?.name ?? id
}

/** Untriaged tickets of every repo, or of one (0 while unknown). Unfiltered: it is the nav count. */
export function useTriageCount(repo?: string | null): number {
  return useTriage(repo ? { repo } : {}).data?.untriaged_count ?? 0
}

/** The age filter the ticket screen came from: the list's navigation state, else `?age=`; undefined when none. */
export function useTriageAge(): string | undefined {
  const state = useLocation().state as { age?: string } | null
  const [params] = useSearchParams()
  if (state?.age) return state.age
  const age = parseFilters(params).age
  return age === 'any' ? undefined : age
}

/** Tickets whose undo still works (0 while unknown): the marker on the Recently triaged tab. */
export function useUndoableCount(repo?: string | null): number {
  return useTriage(repo ? { repo } : {}).data?.recent.filter((r) => r.undo_available).length ?? 0
}

/** The repo's existing GitHub labels, fetched once per session: the picker filters them locally, no call per keystroke. */
export function useRepoLabels(repo: string) {
  return useQuery({
    queryKey: qk.repoLabels(repo), queryFn: () => api.getRepoLabels(repo), staleTime: Infinity, gcTime: Infinity,
    refetchOnWindowFocus: false, refetchOnReconnect: false, retry: false,
  })
}

export interface AppliedBatch { repo: string; batch: string; numbers: number[]; at: number }
export interface ApplyOutcome {
  batches: AppliedBatch[]
  /** reasons the server skipped tickets for, by ticket */
  skipped: { repo: string; number: number; reason: string }[]
  /** repos whose call failed */
  failed: { repo: string; message: string }[]
}

/** Apply the stored suggestions, one call per repo; a repo that fails does not stop the others. */
export function useApplyTriage() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ groups, autonomy, ready }: { groups: Map<string, number[]>; autonomy?: Autonomy; ready?: boolean }): Promise<ApplyOutcome> => {
      const entries = [...groups]
      const results = await Promise.allSettled(entries.map(([repo, numbers]) => (ready ? api.applyTriage(repo, numbers, autonomy, true) : autonomy ? api.applyTriage(repo, numbers, autonomy) : api.applyTriage(repo, numbers))))
      const out: ApplyOutcome = { batches: [], skipped: [], failed: [] }
      results.forEach((res, i) => {
        const repo = entries[i][0]
        if (res.status === 'rejected') {
          out.failed.push({ repo, message: res.reason instanceof Error ? res.reason.message : String(res.reason) })
          return
        }
        const r: BulkApplyResult = res.value
        if (r.applied.length) out.batches.push({ repo, batch: r.batch, numbers: r.applied, at: Date.now() })
        for (const s of r.skipped) out.skipped.push({ repo, number: s.number, reason: s.reason })
      })
      return out
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: ['triage'] }),
  })
}

/** Undo one recently triaged ticket. */
export function useUndoTriage() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { repo: string; number: number }) => api.undoTriage(v.repo, v.number),
    onSettled: () => void qc.invalidateQueries({ queryKey: ['triage'] }),
  })
}

/** Undo every ticket of the batches of one apply. */
export function useUndoBatches() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (batches: AppliedBatch[]): Promise<{ undone: number; skipped: number; remaining: AppliedBatch[] }> => {
      const results = await Promise.allSettled(batches.map((b) => api.undoTriageBatch(b.repo, b.batch)))
      let undone = 0
      let skipped = 0
      let error: unknown = null
      // what a retry still has to undo: a rejected batch whole, a fulfilled one only by its skipped tickets
      const remaining: AppliedBatch[] = []
      for (const [i, res] of results.entries()) {
        if (res.status === 'rejected') {
          error ??= res.reason
          skipped += batches[i].numbers.length
          remaining.push(batches[i])
          continue
        }
        const r: UndoBatchResult = res.value
        undone += r.undone.length
        skipped += r.skipped.length
        if (r.skipped.length > 0) remaining.push({ ...batches[i], numbers: r.skipped.map((s) => s.number) })
      }
      if (undone === 0 && error) throw error
      return { undone, skipped, remaining }
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: ['triage'] }),
  })
}

export interface CloseOutcome {
  closed: { repo: string; number: number }[]
  failed: { repo: string; number: number; message: string }[]
}

/** Close tickets on GitHub, one call per ticket; a ticket that fails keeps its row and does not stop the others. */
export function useCloseTickets() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (v: { tickets: { repo: string; number: number }[]; body: CloseRequest }): Promise<CloseOutcome> => {
      const results = await Promise.allSettled(v.tickets.map((t) => api.closeTriage(t.repo, t.number, v.body)))
      const out: CloseOutcome = { closed: [], failed: [] }
      results.forEach((res, i) => {
        const t = v.tickets[i]
        if (res.status === 'fulfilled') out.closed.push(t)
        else out.failed.push({ ...t, message: res.reason instanceof Error && res.reason.message ? res.reason.message : 'The server refused.' })
      })
      return out
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['triage'] })
      void qc.invalidateQueries({ queryKey: ['repos'] })
    },
  })
}

/** #1215: the guessed cause of a bug found after merge (`repo` is the ticket's: Triage spans repos). */
export function useRegression(repo: string, n: number, enabled: boolean) {
  return useQuery({ enabled, queryKey: qk.regression(repo, n), queryFn: () => api.getRegression(repo, n), staleTime: 30_000, retry: false })
}

export type RegressionAnswerKind = { kind: 'confirm' } | { kind: 'change'; ticket: number } | { kind: 'none' }

/** Confirm the guess, name another ticket, or say it is not a regression; refreshes the view on success. */
export function useAnswerRegression(repo: string, n: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (a: RegressionAnswerKind) =>
      a.kind === 'confirm' ? api.regressionConfirm(repo, n) : a.kind === 'change' ? api.regressionChange(repo, n, a.ticket) : api.regressionNone(repo, n),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.regression(repo, n) }),
  })
}
