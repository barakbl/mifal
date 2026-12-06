import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { Tester, ToggleState } from '@/lib/api/types'
import { MIFAL_REPO } from './lib'

export const REFRESH_MS = 30_000

export function useToggles() {
  return useQuery({ queryKey: qk.toggles(), queryFn: () => api.getToggles(), refetchInterval: REFRESH_MS })
}

/** `repo` = MIFAL_REPO is mifal's own toggle: it goes to `/api/features`, everything else to the service. */
export function useSetToggle() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { repo: string; name: string; state: ToggleState }) =>
      v.repo === MIFAL_REPO ? api.setFeature(v.name, { state: v.state }) : api.setToggle(v.repo, v.name, { state: v.state }),
    onSettled: (_d, _e, v) => qc.invalidateQueries({ queryKey: v.repo === MIFAL_REPO ? qk.features() : qk.toggles() }),
  })
}

export function useToggleHistory(repo: string | null, name: string | null) {
  const own = repo === MIFAL_REPO
  return useQuery({
    queryKey: own ? qk.featureHistory(name ?? '') : qk.toggleHistory(repo ?? '', name ?? ''),
    queryFn: () => (own ? api.getFeatureHistory(name!) : api.getToggleHistory(repo!, name!)),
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

/** Make this machine's current IP the "this machine" tester now. */
export function useRefreshMachineIp() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (repo: string) => api.refreshMachineIp(repo),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.toggles() }),
  })
}

export function useCleanupTicket() {
  return useMutation({
    mutationFn: (v: { repo: string; name: string }) =>
      v.repo === MIFAL_REPO ? api.createFeatureCleanup(v.name) : api.createCleanupTicket(v.repo, v.name),
  })
}

/** Delete a toggle the code no longer declares. */
export function useDeleteFeature() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (name: string) => api.deleteFeature(name),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.features() }),
  })
}

/** The Toggles page was opened: nothing is new any more (clears the nav dot). */
export function useMarkFeaturesSeen() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.markFeaturesSeen(),
    onSuccess: (data) => qc.setQueryData(qk.features(), data),
  })
}
