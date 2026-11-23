import { useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { LogsParams } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

export const AUTO_REFRESH_MS = 5000

export function useLogs(params: LogsParams, auto: boolean) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.logs(repo, params),
    queryFn: () => api.getLogs(repo, params),
    refetchInterval: auto ? AUTO_REFRESH_MS : false,
    placeholderData: (prev) => prev,
  })
}
