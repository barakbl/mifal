import { useQuery } from '@tanstack/react-query'
import { isFeatureOff } from '@/features/challenger/hooks'
import { api, qk } from '@/lib/api/client'

/**
 * The Lab's list, read again every 30 s like the Challenger's. `enabled` is true only once the toggle is known to be on, so a Lab
 * that is off (or unknown) is never asked. A failed refetch keeps the data it had.
 */
export function useExperiments(repo: string, enabled: boolean) {
  return useQuery({
    queryKey: qk.labExperiments(repo),
    queryFn: () => api.getLabExperiments(repo),
    refetchInterval: 30_000,
    enabled,
    retry: (n, e) => !isFeatureOff(e) && n < 2,
  })
}
