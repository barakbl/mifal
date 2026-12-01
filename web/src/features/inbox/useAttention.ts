import { useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'

/** THE attention list: the page, the nav badges, the home section and the dashboard line all read this one query. */
export function useAttention() {
  return useQuery({ queryKey: qk.attention, queryFn: () => api.getAttention(), refetchOnWindowFocus: true })
}

/** Items waiting for the owner (0 while unknown). */
export function useAttentionCount(): number {
  return useAttention().data?.counts.total ?? 0
}
