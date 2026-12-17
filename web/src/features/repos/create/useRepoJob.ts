import { useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'

/** Progress arrives on the bus (`add_job` events set this query's data); the slow poll only covers a dropped stream. */
export const JOB_POLL_MS = 5000

export function useRepoJob(folder: string, pollMs = JOB_POLL_MS) {
  return useQuery({
    queryKey: qk.addJob(folder),
    queryFn: () => api.getAddJobFor(folder),
    refetchInterval: (q) => (q.state.data?.status === 'running' ? pollMs : false),
    retry: false,
  })
}
