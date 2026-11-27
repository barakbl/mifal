import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { BoardCard, MergeOutcomeKind, MergeRules } from '@/lib/api/types'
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

export const MERGE_OUTCOME: Record<MergeOutcomeKind, { label: string; tone: 'ok' | 'warn' | 'fail' | 'muted' | 'info' }> = {
  merged: { label: 'Merged', tone: 'ok' },
  needs_review: { label: 'Needs review', tone: 'warn' },
  conflict: { label: 'Conflict', tone: 'fail' },
  resolving: { label: 'Resolving conflict', tone: 'warn' },
  checks: { label: 'Checks not passing', tone: 'warn' },
  pending: { label: 'Waiting for CI', tone: 'muted' },
  blocked: { label: 'Blocked', tone: 'warn' },
  behind: { label: 'Behind base', tone: 'warn' },
  draft: { label: 'Draft', tone: 'muted' },
  unknown: { label: 'Not ready yet', tone: 'muted' },
  error: { label: 'Merge failed', tone: 'fail' },
  sha_mismatch: { label: 'Commit mismatch', tone: 'fail' },
  merging: { label: 'Merging', tone: 'info' },
  merge_failed: { label: 'Merge failed', tone: 'fail' },
  train: { label: 'Waiting for the train', tone: 'muted' },
}

/** Pill classes per outcome tone: the card badge and the dialog's outcome rows share them. */
export const MERGE_TONE: Record<'ok' | 'warn' | 'fail' | 'muted' | 'info', string> = {
  ok: 'bg-status-ok/12 text-status-ok ring-status-ok/25',
  warn: 'bg-status-warn/12 text-status-warn ring-status-warn/25',
  fail: 'bg-status-fail/8 text-status-fail ring-status-fail/25',
  muted: 'bg-muted text-muted-foreground ring-border',
  info: 'bg-brand/10 text-brand ring-brand/20',
}

/** Outcomes that are still in progress: the card badge shows a spinner for them. */
export function isMergeBusy(outcome: MergeOutcomeKind): boolean {
  return outcome === 'pending' || outcome === 'resolving' || outcome === 'merging'
}

/** Finished tasks with an open, unmerged pull request: what a merge run looks at. */
export function mergeCandidates(cards: BoardCard[]): BoardCard[] {
  return cards.filter((c) => c.run?.pr && c.run.status === 'succeeded' && c.state !== 'closed' && c.merge_state !== 'merged')
}
