import { useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'

export const JOB_POLL_MS = 1500

export function useRepoJob(path: string, pollMs = JOB_POLL_MS) {
  return useQuery({
    queryKey: qk.repoJob(path),
    queryFn: () => api.getRepoJob(path),
    refetchInterval: (q) => (q.state.data?.state === 'running' ? pollMs : false),
    retry: false,
  })
}
