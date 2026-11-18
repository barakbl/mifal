import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { RuntimeStatus } from '@/lib/api/types'

/** Runtime status, kept fresh by SSE `runtime` events (and a slow poll as a fallback). */
export function useRuntime() {
  return useQuery({ queryKey: qk.runtime, queryFn: api.getRuntime, refetchInterval: 30_000 })
}

/** "Sync now": runs a GitHub sync and refreshes the board. */
export function useSyncNow() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: api.sync,
    onSuccess: (status: RuntimeStatus) => {
      qc.setQueryData(qk.runtime, status)
      void qc.invalidateQueries({ queryKey: qk.board })
      if (status.sync_error) toast.error('Sync finished with an error', { description: status.sync_error })
      else toast.success('Synced with GitHub')
    },
    onError: (e: Error) => toast.error('Sync failed', { description: e.message }),
  })
}

/** Pause / resume the runtime (pausing stops new runs from starting). */
export function usePauseResume() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (pause: boolean) => (pause ? api.pauseRuntime() : api.resumeRuntime()),
    onSuccess: (status: RuntimeStatus, pause) => {
      qc.setQueryData(qk.runtime, status)
      void qc.invalidateQueries({ queryKey: qk.board })
      toast.success(pause ? 'Runtime paused' : 'Runtime resumed')
    },
    onError: (e: Error) => toast.error('Could not change the runtime', { description: e.message }),
  })
}
