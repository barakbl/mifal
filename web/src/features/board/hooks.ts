import { useCallback, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { claimOwner, conflictReason, errorBody } from '@/features/workflows/hooks'
import { api, qk } from '@/lib/api/client'
import type { Board, BoardCard, ReplaceFacts, RunSummary } from '@/lib/api/types'
import { useRepoId, workflowBoardPath } from '@/lib/repo'
import { expectOf, optimisticBacklog, optimisticMerge, optimisticReady, optimisticRemove, optimisticTriage } from './lib'
import { replaceFacts, type ReplaceChoice } from './replaces'

/** The board of one workflow, live via SSE `board` events with a 30 s poll as a fallback. */
export function useBoard(workflow: string, enabled = true) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.workflowBoard(repo, workflow),
    queryFn: () => api.getWorkflowBoard(repo, workflow),
    enabled,
    refetchInterval: 30_000,
    placeholderData: (prev) => prev,
  })
}

export interface BoardActions {
  sendToReady: (n: number, before?: number | null) => Promise<void>
  /** reorder the merge line: put the card before `before` (null = the end of the line) */
  moveInLine: (n: number, before: number | null) => Promise<void>
  /** Backlog of this board: keeps the claim, cancels the runs; an umbrella can hold its open sub-tickets too */
  moveToBacklog: (n: number, opts?: { holdSubs?: boolean }) => Promise<void>
  /** no board: the ticket goes back to the Triage page */
  moveToTriage: (n: number) => Promise<void>
  /** hand the issue to another (active) workflow: it lands in that workflow's Backlog, claimed */
  claimTo: (n: number, workflow: string, workflowName?: string) => Promise<void>
  cancelRun: (n: number) => Promise<void>
  retry: (n: number, mode: 'scratch' | 'resume') => Promise<void>
  /** close a failed task with an optional reason: it is deleted from the board */
  closeFailed: (n: number, reason: string) => Promise<void>
  /** rerun only the reviews of the issue's PR (no re-plan, no re-code) */
  rerunReviews: (n: number) => Promise<void>
  /** mark (or unmark) the task as reviewed by a person: the merge manager merges review-rule PRs only then */
  setReviewed: (n: number, reviewed: boolean) => Promise<void>
  /** take the task's draft PR out of draft (the server retries a GitHub error for about 20 s) */
  markReady: (n: number) => Promise<void>
  /** tickets whose Mark ready request is in flight: the card button and the card menu share it */
  markingReady?: ReadonlySet<number>
}

/** Board mutations with optimistic cache updates, rollback and a toast on failure. */
export function useBoardActions(workflow: string, askReplace?: (facts: ReplaceFacts, choice: ReplaceChoice, number: number) => void): BoardActions {
  const qc = useQueryClient()
  const repo = useRepoId()
  const navigate = useNavigate()
  const key = qk.workflowBoard(repo, workflow)
  // one in-flight Mark ready per ticket (the server retries a GitHub error for up to ~20 s): the card button and the menu share it
  const markingRef = useRef(new Set<number>())
  const [markingReady, setMarkingReady] = useState<ReadonlySet<number>>(() => new Set())

  const optimistic = useCallback(
    async (
      n: number,
      patch: ((b: Board) => Board) | null,
      call: (confirmReplace: boolean) => Promise<Board | RunSummary | void>,
      failTitle: string,
      okMessage?: string | { title: string; description: string },
      confirmReplace = false,
      /** "Continue on the PR": the call that goes on without a reset */
      keep?: () => void,
    ): Promise<void> => {
      await qc.cancelQueries({ queryKey: key })
      const prev = qc.getQueryData<Board>(key)
      if (prev && patch) qc.setQueryData<Board>(key, patch(prev))
      try {
        const res = await call(confirmReplace)
        // the answer is the board of `workflow`, or (return to backlog) of the previous owner: only ours is cached here
        if (res && 'columns' in res && (!res.workflow || res.workflow === workflow)) qc.setQueryData<Board>(key, res)
        if (res && 'notice' in res && res.notice) toast.info(res.notice)
        if (typeof okMessage === 'string') toast.success(okMessage)
        else if (okMessage) toast.success(okMessage.title, { description: okMessage.description })
      } catch (e) {
        if (prev) qc.setQueryData<Board>(key, prev)
        const reason = conflictReason(e)
        const replaces = replaceFacts(e)
        if (replaces !== null && askReplace && keep) {
          // a reset of a branch with an open PR: ask first (continue on it, or repeat the same call with the confirm)
          askReplace(replaces, {
            onContinue: keep,
            onStartOver: () => void optimistic(n, patch, call, failTitle, okMessage, true, keep),
          }, n)
        } else if (reason === 'claimed') {
          // owned by another workflow: say which, and link to its board
          const owner = claimOwner(e)
          toast.error(`#${n} belongs to another workflow`, {
            description: owner ? `It is claimed by “${owner}”. Move it to this workflow first.` : 'Move it to this workflow first.',
            action: owner ? { label: 'Open board', onClick: () => navigate(workflowBoardPath(repo, owner)) } : undefined,
          })
        } else if (reason === 'stale') {
          // the board was behind: show what the card is now and refetch
          const card = errorBody(e).card as BoardCard | null | undefined
          const col = card ? prev?.columns.find((c) => c.id === card.column) : undefined
          const was = prev?.cards.find((c) => c.number === n)?.column
          // the card is still in the column the board showed: it left the line (or changed in place), so "now <same column>" explains nothing
          if (col && was === col.id) toast.error(`#${n} is no longer in the line. Nothing was moved.`)
          else toast.error(`#${n} changed${col ? ` (now ${col.title})` : ''}. Nothing was moved.`)
          void qc.invalidateQueries({ queryKey: key })
        } else if (reason === 'run_active' || reason === 'not_in_ready' || reason === 'not_failed' || reason === 'in_lane' || reason === 'in_turn' || reason === 'above_turn' || reason === 'above_base' || reason === 'below_stacked') {
          toast.error(e instanceof Error ? e.message : failTitle)
          void qc.invalidateQueries({ queryKey: key })
        } else if (reason === 'workflow_inactive') {
          toast.error('This workflow is inactive', { description: 'Activate a version on the Workflows page first.' })
        } else {
          toast.error(failTitle, { description: e instanceof Error ? e.message : undefined })
        }
      } finally {
        void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
        void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
        void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
        void qc.invalidateQueries({ queryKey: qk.issue(repo, n) })
      }
    },
    [qc, repo, key, navigate, workflow, askReplace],
  )

  return useMemo<BoardActions>(
    () => ({
      sendToReady: (n, before = null) => {
        const expect = expectOf(qc.getQueryData<Board>(key)?.cards.find((c) => c.number === n))
        const patch = (b: Board) => optimisticReady(b, n, before)
        const send = (confirm: boolean, keepPr = false) =>
          api.moveIssue(repo, n, { to: 'ready', workflow, before, expect, ...(confirm ? { confirm_replace: true } : {}), ...(keepPr ? { keep_pr: true } : {}) })
        const failTitle = `Could not send #${n} to Ready`
        const keep = () => void optimistic(n, patch, () => send(false, true), failTitle)
        return optimistic(n, patch, (confirm) => send(confirm), failTitle, undefined, false, keep)
      },
      moveInLine: (n, before) => {
        const expect = expectOf(qc.getQueryData<Board>(key)?.cards.find((c) => c.number === n))
        return optimistic(n, (b) => optimisticMerge(b, n, before), () => api.moveIssue(repo, n, { to: 'merge', workflow, before, expect }), `Could not move #${n} in the line`)
      },
      moveToBacklog: (n, opts) =>
        optimistic(
          n, (b) => optimisticBacklog(b, n),
          () => api.moveIssue(repo, n, { to: 'backlog', workflow, ...(opts?.holdSubs ? { hold_sub_tickets: true } : {}) }),
          `Could not move #${n} to the backlog`,
        ),
      moveToTriage: (n) =>
        optimistic(n, (b) => optimisticTriage(b, n), () => api.moveIssue(repo, n, { to: 'triage' }), `Could not send #${n} back to Triage`),
      claimTo: (n, to, name) =>
        optimistic(
          n,
          (b) => optimisticRemove(b, n),
          async () => { await api.claimIssue(repo, n, { workflow: to }) },
          `Could not move #${n} to ${name ?? to}`,
          `Moved #${n} to ${name ?? to}`,
        ),
      cancelRun: (n) =>
        optimistic(n, null, () => api.cancelIssue(repo, n), `Could not cancel the run for #${n}`, `Cancelling the run for #${n}`),
      retry: (n, mode) => {
        const card = qc.getQueryData<Board>(key)?.cards.find((c) => c.number === n)
        // a card in Failed is retried from the board: the server refuses it when the card changed meanwhile
        const expect = card?.column === 'failed' ? expectOf(card) : undefined
        const go = (m: 'scratch' | 'resume', confirm: boolean) =>
          api.retryIssue(repo, n, { mode: m, ...(expect ? { workflow, expect } : {}), ...(confirm ? { confirm_replace: true } : {}) })
        const failTitle = `Could not retry #${n}`
        // "Continue on the PR" is a resume from the failed step
        const keep = () => void optimistic(n, null, () => go('resume', false), failTitle, `Resuming #${n} from the failed step`)
        return optimistic(
          n,
          mode === 'scratch' ? (b) => optimisticReady(b, n, null) : null,
          (confirm) => go(mode, confirm),
          failTitle,
          mode === 'resume' ? `Resuming #${n} from the failed step` : `Retrying #${n} from scratch`,
          false,
          keep,
        )
      },
      closeFailed: (n, reason) =>
        optimistic(n, (b) => optimisticRemove(b, n), () => api.closeFailed(repo, n, reason), `Could not close #${n}`, `Closed #${n}`),
      rerunReviews: (n) =>
        optimistic(n, null, () => api.rerunReviews(repo, n), `Could not rerun the reviews of #${n}`, `Rerunning the reviews of #${n}`),
      markReady: async (n) => {
        if (markingRef.current.has(n)) return
        markingRef.current.add(n)
        setMarkingReady(new Set(markingRef.current))
        try {
          await optimistic(n, null, () => api.markReady(repo, n), `Could not mark the PR of #${n} ready`, `The PR of #${n} is ready for review`)
        } finally {
          markingRef.current.delete(n)
          setMarkingReady(new Set(markingRef.current))
        }
      },
      setReviewed: (n, reviewed) =>
        optimistic(
          n,
          (b) => ({ ...b, cards: b.cards.map((c) => (c.number === n ? { ...c, merge_reviewed: reviewed } : c)) }),
          () => api.setReviewed(repo, n, reviewed),
          `Could not update #${n}`,
          reviewed
            ? { title: `#${n} marked as reviewed`, description: 'It is not merged yet: the next merge run merges it (Merge in the toolbar).' }
            : `#${n} is no longer marked as reviewed`,
        ),
      markingReady,
    }),
    [optimistic, qc, key, repo, workflow, markingReady],
  )
}
