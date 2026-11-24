import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { MergeOutcomeKind, MergeRules } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

export function useMergeRules(workflow: string, enabled = true) {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.mergeRules(repo, workflow), queryFn: () => api.getMergeRules(repo, workflow), enabled })
}

export function useSaveMergeRules(workflow: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (rules: MergeRules) => api.putMergeRules(repo, workflow, rules),
    onSuccess: (rules) => qc.setQueryData(qk.mergeRules(repo, workflow), rules),
  })
}

/** Runs the merge manager for the board (or one task); the board reloads to show the outcomes. */
export function useRunMerge(workflow: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (number?: number) => api.runMerge(repo, workflow, number),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) })
    },
  })
}

export const MERGE_OUTCOME: Record<MergeOutcomeKind, { label: string; tone: 'ok' | 'warn' | 'fail' | 'muted' }> = {
  merged: { label: 'Merged', tone: 'ok' },
  needs_review: { label: 'Needs review', tone: 'warn' },
  conflict: { label: 'Conflict', tone: 'fail' },
  checks: { label: 'Checks not passing', tone: 'warn' },
  unknown: { label: 'Not ready yet', tone: 'muted' },
  error: { label: 'Merge failed', tone: 'fail' },
}
