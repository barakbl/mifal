import { HOLD_PREFIX } from '@/features/autonomy/lib'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useRef } from 'react'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { BoardCard, MergeOutcomeKind, MergeRules } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

export function useMergeRules(workflow: string, enabled = true) {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.mergeRules(repo, workflow), queryFn: () => api.getMergeRules(repo, workflow), enabled })
}

/** Check names seen on the base branch head: suggestions for the required checks. */
export function useMergeCheckNames(workflow: string, enabled = true) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.mergeCheckNames(repo, workflow),
    queryFn: () => api.getMergeCheckNames(repo, workflow),
    enabled,
    staleTime: 60_000,
  })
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

/** Retry merge on a card: runs the merge manager for that one task (a failed stage on the same head always restarts)
 * and toasts what the server answered. */
export function useRetryMerge(workflow: string) {
  const { mutateAsync } = useRunMerge(workflow)
  const inFlight = useRef(new Set<number>())
  return useCallback(
    async (number: number) => {
      // A double tap must not start two requests for the same task.
      if (inFlight.current.has(number)) return
      inFlight.current.add(number)
      const id = toast.loading(`Retrying the merge of #${number}…`)
      try {
        const res = await mutateAsync(number)
        const o = res.outcomes.find((x) => x.number === number)
        if (!o) toast.error(`#${number} could not be merged`, { id, description: 'It has no finished run with an open PR.' })
        else if (o.outcome === 'merging') toast.success(`Merging #${number} again`, { id, description: 'The card shows In progress, then Merged or Merge failed.' })
        else if (o.outcome === 'merged') toast.success(`#${number} is merged`, { id })
        else toast.error(`#${number}: ${MERGE_OUTCOME[o.outcome].label}`, { id, description: o.detail })
      } catch (e) {
        toast.error(`Could not retry the merge of #${number}`, { id, description: e instanceof Error ? e.message : undefined })
      } finally {
        inFlight.current.delete(number)
      }
    },
    [mutateAsync],
  )
}

/** "Merge anyway" on the red-main banner: lifts the pause for that base commit and reloads the board. */
export function useOverrideBaseHealth(workflow: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (sha: string) => api.overrideBaseHealth(repo, workflow, sha),
    onSuccess: () => toast.success('Merging resumes for this commit of main'),
    onError: (e: Error) => toast.error('Could not lift the pause', { description: e.message }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) })
    },
  })
}

/** "Re-run failed jobs" on the red-main banner: one more rerun of the red base commit, past the automatic limit. */
export function useRerunBaseHealth(workflow: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.rerunBaseHealth(repo, workflow),
    onSuccess: () => toast.success('Re-running the failed jobs of main'),
    onError: (e: Error) => toast.error('Could not re-run the failed jobs', { description: e.message }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) })
    },
  })
}

/** A task whose merge failed: its card offers Retry merge. */
export function canRetryMerge(card: Pick<BoardCard, 'merge_state'>): boolean {
  return card.merge_state === 'merge_failed' || card.merge_state === 'sha_mismatch'
}

/** A task that can't merge (failed merge or conflict with main): its card offers Send back. */
export function canSendBackFromMerge(card: Pick<BoardCard, 'merge_state'>): boolean {
  return canRetryMerge(card) || card.merge_state === 'conflict'
}

export const MERGE_OUTCOME: Record<MergeOutcomeKind, { label: string; tone: 'ok' | 'warn' | 'fail' | 'muted' | 'info' }> = {
  merged: { label: 'Merged', tone: 'ok' },
  needs_review: { label: 'Needs review', tone: 'warn' },
  conflict: { label: 'Conflict', tone: 'fail' },
  resolving: { label: 'Resolving conflict', tone: 'warn' },
  checks: { label: 'Checks not passing', tone: 'warn' },
  pending: { label: 'Waiting for CI', tone: 'warn' },
  blocked: { label: 'Blocked', tone: 'warn' },
  behind: { label: 'Behind base', tone: 'warn' },
  draft: { label: 'Draft', tone: 'muted' },
  unknown: { label: 'Not ready yet', tone: 'muted' },
  error: { label: 'Merge failed', tone: 'fail' },
  sha_mismatch: { label: 'Commit mismatch', tone: 'fail' },
  merging: { label: 'In progress', tone: 'info' },
  merge_failed: { label: 'Merge failed', tone: 'fail' },
  train: { label: 'Queued', tone: 'muted' },
  base_red: { label: 'Paused: main is red', tone: 'warn' },
}

/** Pill classes per outcome tone: the card badge and the dialog's outcome rows share them. */
export const MERGE_TONE: Record<'ok' | 'warn' | 'fail' | 'muted' | 'info', string> = {
  ok: 'bg-status-ok/12 text-status-ok-text ring-status-ok/25',
  warn: 'bg-status-warn/12 text-status-warn-text ring-status-warn/25',
  fail: 'bg-status-fail/8 text-status-fail-text ring-status-fail/25',
  muted: 'bg-muted text-muted-foreground ring-border',
  info: 'bg-brand/10 text-brand ring-brand/20',
}

export type MergeTone = 'ok' | 'warn' | 'fail' | 'muted' | 'info'

export interface MergeBadge { label: string; tone: MergeTone; busy: boolean; aria: string }

type BadgeCard = Pick<BoardCard, 'merge_state' | 'merge_step' | 'merge_line_pos' | 'merge_line_after' | 'merge_detail' | 'merge_reviewed'>

/** The merge is held for the owner's approval of the high-risk decisions (autonomy 3, #622). */
export function isDecisionHold(card: { merge_state?: string | null; merge_detail?: string | null; merge_held?: boolean }): boolean {
  if (card.merge_state !== 'needs_review') return false
  if (card.merge_held != null) return card.merge_held
  return (card.merge_detail ?? '').startsWith(HOLD_PREFIX) // an older server

}

/** The badge of a card in the Merge column: In progress for the card holding the turn, Queued · #k / Queued · after #N for
 * the ones waiting, the outcome label for every other state. Only a running thing spins. */
export function mergeBadge(card: BadgeCard & { merge_state: MergeOutcomeKind }): MergeBadge {
  const st = card.merge_state
  if (st === 'merging') {
    const step = card.merge_step ?? ''
    // no step at all (an older server) means a merge that is running
    if (step === 'queued' || step === 'stepped_aside') {
      const pos = card.merge_line_pos
      return pos != null
        ? { label: `Queued · #${pos}`, tone: 'muted', busy: false, aria: `Queued, number ${pos} in line` }
        : { label: 'Queued', tone: 'muted', busy: false, aria: 'Queued' }
    }
    // a head card paused on a red main holds the turn but is not running anything
    return { label: 'In progress', tone: 'info', busy: step !== 'paused', aria: 'In progress' }
  }
  if (st === 'train') {
    const after = card.merge_line_after ?? Number(/after #(\d+)/.exec(card.merge_detail ?? '')?.[1] ?? NaN)
    return Number.isFinite(after)
      ? { label: `Queued · after #${after}`, tone: 'muted', busy: false, aria: `Queued, after #${after}` }
      : { label: 'Queued', tone: 'muted', busy: false, aria: 'Queued' }
  }
  const m = MERGE_OUTCOME[st]
  if (isDecisionHold(card)) return { label: HOLD_PREFIX, tone: m.tone, busy: false, aria: HOLD_PREFIX }
  const label = st === 'needs_review' && card.merge_reviewed ? 'Reviewed' : m.label
  return { label, tone: m.tone, busy: st === 'pending' || st === 'resolving', aria: label }
}

/** Finished tasks with an open, unmerged pull request: what a merge run looks at. */
export function mergeCandidates(cards: BoardCard[]): BoardCard[] {
  return cards.filter((c) => c.run?.pr && c.run.status === 'succeeded' && c.state !== 'closed' && c.merge_state !== 'merged')
}
