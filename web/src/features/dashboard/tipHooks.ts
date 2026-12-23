import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { TipReportParams, TipVerdictKey } from '@/lib/api/types'

/** The post-mortem of the Planner's tips (#1309). Nothing here starts a model call except `useWritePostmortem`, which a click runs. */
export function useTipReport(repo: string, p: TipReportParams) {
  return useQuery({ queryKey: [...qk.tipReport(repo), p], queryFn: () => api.getTipReport(repo, p) })
}

function useRefresh(repo: string) {
  const qc = useQueryClient()
  return () => void qc.invalidateQueries({ queryKey: qk.tipReport(repo) })
}

export function useCorrection(repo: string) {
  const refresh = useRefresh(repo)
  return {
    save: useMutation({
      mutationFn: (v: { ticket: string; seq: number; verdict: TipVerdictKey; note: string }) => api.setTipCorrection(repo, v.ticket, v.seq, v.verdict, v.note),
      onSuccess: refresh,
    }),
    takeBack: useMutation({
      mutationFn: (v: { ticket: string; seq: number }) => api.takeBackTipCorrection(repo, v.ticket, v.seq),
      onSuccess: refresh,
    }),
  }
}

export function useWritePostmortem(repo: string, p: TipReportParams) {
  const refresh = useRefresh(repo)
  return useMutation({ mutationFn: () => api.writePostmortem(repo, p), onSettled: refresh })
}

export function useRuleActions(repo: string) {
  const refresh = useRefresh(repo)
  return {
    decide: useMutation({
      mutationFn: (v: { id: string; index: number; action: 'accept' | 'reject'; text?: string }) => api.decideTipRule(repo, v.id, v.index, v.action, v.text),
      onSettled: refresh, // a 409 (already decided) reloads the stored state too
    }),
    remove: useMutation({ mutationFn: (id: string) => api.removeTipRule(repo, id), onSuccess: refresh }),
  }
}
