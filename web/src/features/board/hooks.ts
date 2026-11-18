import { useCallback, useMemo } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { Board, RunSummary } from '@/lib/api/types'
import { optimisticBacklog, optimisticReady } from './lib'

/** The board, live via SSE `board` events with a 30 s poll as a fallback. */
export function useBoard() {
  return useQuery({
    queryKey: qk.board,
    queryFn: api.getBoard,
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

  const optimistic = useCallback(
    async (
      n: number,
      patch: ((b: Board) => Board) | null,
      call: () => Promise<Board | RunSummary | void>,
      failTitle: string,
      okMessage?: string,
    ) => {
      await qc.cancelQueries({ queryKey: qk.board })
      const prev = qc.getQueryData<Board>(qk.board)
      if (prev && patch) qc.setQueryData<Board>(qk.board, patch(prev))
      try {
        const res = await call()
        if (res && 'columns' in res) qc.setQueryData<Board>(qk.board, res)
        if (okMessage) toast.success(okMessage)
      } catch (e) {
        if (prev) qc.setQueryData<Board>(qk.board, prev)
        toast.error(failTitle, { description: e instanceof Error ? e.message : undefined })
      } finally {
        void qc.invalidateQueries({ queryKey: qk.board })
        void qc.invalidateQueries({ queryKey: ['runs'] })
        void qc.invalidateQueries({ queryKey: qk.issue(n) })
      }
    },
    [qc],
  )

  return useMemo<BoardActions>(
    () => ({
      sendToReady: (n, before = null) =>
        optimistic(n, (b) => optimisticReady(b, n, before), () => api.moveIssue(n, { to: 'ready', before }), `Could not send #${n} to Ready`),
      moveToBacklog: (n) =>
        optimistic(n, (b) => optimisticBacklog(b, n), () => api.moveIssue(n, { to: 'backlog' }), `Could not move #${n} to Backlog`),
      cancelRun: (n) =>
        optimistic(n, null, () => api.cancelIssue(n), `Could not cancel the run for #${n}`, `Cancelling the run for #${n}`),
      retry: (n, mode) =>
        optimistic(
          n,
          mode === 'scratch' ? (b) => optimisticReady(b, n, null) : null,
          () => api.retryIssue(n, { mode }),
          `Could not retry #${n}`,
          mode === 'resume' ? `Resuming #${n} from the failed step` : `Retrying #${n} from scratch`,
        ),
    }),
    [optimistic],
  )
}
