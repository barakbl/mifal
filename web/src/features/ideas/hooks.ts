import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { Idea, IdeaPatch, NewIdea } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** Every idea of the repo, closed ones too: search, filters and grouping all run on this list in the browser. */
export function useIdeas() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.ideas(repo), queryFn: () => api.listIdeas(repo) })
}

/** Capture an idea (page box or header quick add). The error is left to the caller, which keeps the text. */
export function useCreateIdea() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: NewIdea) => api.createIdea(repo, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.ideas(repo) }),
  })
}

export function usePatchIdea() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: IdeaPatch }): Promise<Idea> => api.patchIdea(repo, id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.ideas(repo) }),
  })
}

export function useDeleteIdea() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.deleteIdea(repo, id),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.ideas(repo) }),
  })
}
