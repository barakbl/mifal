import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { ManagerEventFilter } from '@/lib/api/types'

export const PAGE = 50

export function useManagerLog(repo: string, filter: Omit<ManagerEventFilter, 'before_id' | 'limit'>) {
  return useInfiniteQuery({
    queryKey: qk.managerLog(repo, filter),
    queryFn: ({ pageParam }) => api.queryManagerEvents(repo, { ...filter, limit: PAGE, before_id: pageParam }),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) => (last.length >= PAGE ? last[last.length - 1].id : undefined),
    refetchInterval: 30_000,
  })
}

export function useManagerSummary(repo: string, days = 14) {
  return useQuery({
    queryKey: qk.managerSummary(repo, days),
    queryFn: () => api.getManagerSummary(repo, days),
    refetchInterval: 30_000,
    placeholderData: keepPreviousData, // paging to older days widens the window: keep the numbers meanwhile
  })
}

export function useUndo(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.undoManagerEvent(repo, id),
    onSuccess: (res) => toast.success(res.message || 'Undone'),
    onError: (e: Error) => toast.error('Could not undo', { description: e.message }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'manager'] })
      void qc.invalidateQueries({ queryKey: ['repo', repo] })
      void qc.invalidateQueries({ queryKey: ['attention'] })
    },
  })
}
