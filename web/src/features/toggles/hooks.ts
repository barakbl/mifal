import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { Tester, ToggleState } from '@/lib/api/types'

export const REFRESH_MS = 30_000

export function useToggles() {
  return useQuery({ queryKey: qk.toggles(), queryFn: () => api.getToggles(), refetchInterval: REFRESH_MS })
}

export function useSetToggle() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { repo: string; name: string; state: ToggleState }) => api.setToggle(v.repo, v.name, { state: v.state }),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.toggles() }),
  })
}

export function useToggleHistory(repo: string | null, name: string | null) {
  return useQuery({
    queryKey: qk.toggleHistory(repo ?? '', name ?? ''),
    queryFn: () => api.getToggleHistory(repo!, name!),
    enabled: !!repo && !!name,
  })
}

export function usePutTesters() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { repo: string; testers: Tester[] }) => api.putTesters(v.repo, v.testers),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.toggles() }),
  })
}

export function useCleanupTicket() {
  return useMutation({ mutationFn: (v: { repo: string; name: string }) => api.createCleanupTicket(v.repo, v.name) })
}
