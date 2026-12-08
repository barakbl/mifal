import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { TriageRequest } from '@/lib/api/types'

/** The untriaged tickets of a repo with Haiku's stored suggestions. */
export function useRepoTriage(repo: string) {
  return useQuery({ queryKey: qk.triage(repo), queryFn: () => api.getRepoTriage(repo) })
}

/** Boards of the repo: a board is a workflow with an active version. */
export function useRepoBoards(repo: string) {
  return useQuery({ queryKey: qk.workflows(repo), queryFn: () => api.listWorkflows(repo) })
}

export function useTriageSave(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ number, body }: { number: number; body: TriageRequest }) => api.triageTicket(repo, number, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.triage(repo) })
      void qc.invalidateQueries({ queryKey: qk.workflows(repo) }) // tab counts
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] }) // the boards
      void qc.invalidateQueries({ queryKey: qk.repos })
    },
  })
}
