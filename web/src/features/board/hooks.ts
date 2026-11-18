import { useCallback, useMemo } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { Board, RunSummary } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { optimisticBacklog, optimisticReady } from './lib'

/** The board, live via SSE `board` events with a 30 s poll as a fallback. */
export function useBoard() {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.board(repo),
    queryFn: () => api.getBoard(repo),
    refetchInterval: 30_000,
    placeholderData: (prev) => prev,
  })
}

export interface BoardActions {
  sendToReady: (n: number, before?: number | null) => Promise<void>
  moveToBacklog: (n: number) => Promise<void>
  cancelRun: (n: number) => Promise<void>
  retry: (n: number, mode: 'scratch' | 'resume') => Promise<void>
}

/** Board mutations with optimistic cache updates, rollback and a toast on failure. */
export function useBoardActions(): BoardActions {
  const qc = useQueryClient()
  const repo = useRepoId()

  const optimistic = useCallback(
    async (
      n: number,
      patch: ((b: Board) => Board) | null,
      call: () => Promise<Board | RunSummary | void>,
      failTitle: string,
      okMessage?: string,
    ) => {
      await qc.cancelQueries({ queryKey: qk.board(repo) })
      const prev = qc.getQueryData<Board>(qk.board(repo))
      if (prev && patch) qc.setQueryData<Board>(qk.board(repo), patch(prev))
      try {
        const res = await call()
        if (res && 'columns' in res) qc.setQueryData<Board>(qk.board(repo), res)
        if (okMessage) toast.success(okMessage)
      } catch (e) {
        if (prev) qc.setQueryData<Board>(qk.board(repo), prev)
        toast.error(failTitle, { description: e instanceof Error ? e.message : undefined })
      } finally {
        void qc.invalidateQueries({ queryKey: qk.board(repo) })
        void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
        void qc.invalidateQueries({ queryKey: qk.issue(repo, n) })
      }
    },
    [qc, repo],
  )

  return useMemo<BoardActions>(
    () => ({
      sendToReady: (n, before = null) =>
        optimistic(n, (b) => optimisticReady(b, n, before), () => api.moveIssue(repo, n, { to: 'ready', before }), `Could not send #${n} to Ready`),
      moveToBacklog: (n) =>
        optimistic(n, (b) => optimisticBacklog(b, n), () => api.moveIssue(repo, n, { to: 'backlog' }), `Could not move #${n} to Backlog`),
      cancelRun: (n) =>
        optimistic(n, null, () => api.cancelIssue(repo, n), `Could not cancel the run for #${n}`, `Cancelling the run for #${n}`),
      retry: (n, mode) =>
        optimistic(
          n,
          mode === 'scratch' ? (b) => optimisticReady(b, n, null) : null,
          () => api.retryIssue(repo, n, { mode }),
          `Could not retry #${n}`,
          mode === 'resume' ? `Resuming #${n} from the failed step` : `Retrying #${n} from scratch`,
        ),
    }),
    [optimistic, repo],
  )
}
