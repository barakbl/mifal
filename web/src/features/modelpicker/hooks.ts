import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { Effort, IssueModelBody, ModelFamily } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { APPLIES_NEXT } from './lib'

/** A ticket's own Coder model and effort (null = Default) and what Default resolves to. */
export function useIssueModel(number: number | null | undefined) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.issueModel(repo, number ?? 0),
    queryFn: () => api.getIssueModel(repo, number as number),
    enabled: number != null && number > 0,
  })
}

/** The price of a change (Coder per round), for the confirm dialog. */
export function useModelEstimate(number: number, model: ModelFamily | null, effort: Effort | null, enabled: boolean) {
  const repo = useRepoId()
  return useQuery({
    queryKey: ['repo', repo, 'issue', number, 'model-estimate', model, effort] as const,
    queryFn: () => api.getModelEstimate(repo, number, model, effort),
    enabled,
    staleTime: 0,
    gcTime: 0,
  })
}

export function useSetIssueModel(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: IssueModelBody) => api.setIssueModel(repo, number, body),
    onSuccess: (s) => {
      qc.setQueryData(qk.issueModel(repo, number), s)
      toast.success(`#${number}: Coder model and effort saved`, { description: APPLIES_NEXT })
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] }) // the board's card chip
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'run'] })
    },
    onError: (e: Error) => toast.error('Could not change the model and effort', { description: e.message }),
  })
}
