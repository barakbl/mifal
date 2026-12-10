import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { Autonomy } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { APPLIES_NEXT, autonomyLabel } from './lib'

/** The board's default level; `workflow` null = not known yet (disabled). */
export function useBoardAutonomy(workflow: string | null | undefined) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.autonomy(repo, workflow ?? ''),
    queryFn: () => api.getAutonomy(repo, workflow as string),
    enabled: !!workflow,
  })
}

export function useSetBoardAutonomy(workflow: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (level: Autonomy) => api.setAutonomy(repo, workflow, level),
    onSuccess: (s) => {
      qc.setQueryData(qk.autonomy(repo, workflow), s)
      toast.success(`Default autonomy: ${autonomyLabel(s.level)}`, { description: 'Tickets without their own level use it from their next planning step.' })
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, workflow) }),
    onError: (e: Error) => toast.error('Could not save the default autonomy', { description: e.message }),
  })
}

/** A ticket's own level (null = the board default) and the level that applies. */
export function useIssueAutonomy(number: number | null | undefined) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.issueAutonomy(repo, number ?? 0),
    queryFn: () => api.getIssueAutonomy(repo, number as number),
    enabled: number != null && number > 0,
  })
}

export function useSetIssueAutonomy(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (level: Autonomy | null) => api.setIssueAutonomy(repo, number, level),
    onSuccess: (s) => {
      qc.setQueryData(qk.issueAutonomy(repo, number), s)
      toast.success(`#${number}: ${autonomyLabel(s.effective)}`, { description: APPLIES_NEXT })
    },
    onError: (e: Error) => toast.error('Could not change the autonomy', { description: e.message }),
  })
}
