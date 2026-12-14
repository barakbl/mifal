import { useCallback, useRef, useState } from 'react'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, HttpError, qk } from '@/lib/api/client'
import type { DailyItem, DailyItemRequest, DailyView } from '@/lib/api/types'

export const PAGE = 20

/** The history, newest first, one page more at a time. */
export function useDailies(repo: string) {
  return useInfiniteQuery({
    queryKey: qk.dailies(repo),
    queryFn: ({ pageParam }) => api.listDailies(repo, PAGE, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.offset + last.items.length < last.total && last.items.length > 0 ? last.offset + last.items.length : undefined),
  })
}

export const POLL_SUMMARY_MS = 2000
export const POLL_RUNNING_MS = 5000
/** The summary is read again for this long after the page opened; then the page asks for a refresh. */
export const POLL_CAP_MS = 5 * 60 * 1000

/**
 * One daily. While the summary is written it is read every 2 s, for at most 5 minutes (then `stalled` is true and
 * `refresh` starts over). A daily that is still running is read every 5 s so the page turns into the result when it ends.
 */
export function useDaily(repo: string, id: number) {
  const since = useRef<number | null>(null)
  const [stalled, setStalled] = useState(false)
  const query = useQuery({
    queryKey: qk.daily(repo, id),
    queryFn: () => api.getDaily(repo, id),
    refetchInterval: (q) => {
      const status = q.state.data?.status
      if (status === 'starting' || status === 'running') return POLL_RUNNING_MS
      if (status !== 'summarizing') return false
      since.current ??= Date.now()
      if (Date.now() - since.current > POLL_CAP_MS) {
        queueMicrotask(() => setStalled(true))
        return false
      }
      return POLL_SUMMARY_MS
    },
  })
  const { refetch } = query
  const refresh = useCallback(() => {
    since.current = Date.now()
    setStalled(false)
    void refetch()
  }, [refetch])
  return { ...query, stalled, refresh }
}

export function useRetrySummary(repo: string, id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.retryDailySummary(repo, id),
    onSuccess: (view) => qc.setQueryData(qk.daily(repo, id), view),
  })
}

/** One tap on an item. The answer replaces the item in the cached daily; a 409 (decided meanwhile) reads the daily again. */
export function useDecideItem(repo: string, id: number) {
  const qc = useQueryClient()
  return useMutation<DailyItem, Error, { itemId: string; body: DailyItemRequest }>({
    mutationFn: ({ itemId, body }) => api.decideDailyItem(repo, id, itemId, body),
    onSuccess: (item) => {
      qc.setQueryData<DailyView>(qk.daily(repo, id), (v) => v && { ...v, item_list: v.item_list.map((i) => (i.id === item.id ? item : i)) })
      void qc.invalidateQueries({ queryKey: qk.dailies(repo) })
      if (item.status === 'ticket') {
        // a new ticket lands on a board: only the board, issue and run lists change
        void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
        void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
        void qc.invalidateQueries({ queryKey: ['repo', repo, 'issue'] })
        void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
        void qc.invalidateQueries({ queryKey: qk.attention })
      }
    },
    onError: (e) => {
      if (e instanceof HttpError && e.status === 409) void qc.invalidateQueries({ queryKey: qk.daily(repo, id) })
    },
  })
}
