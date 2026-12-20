import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { Idea, IdeaLinkKind, IdeaPatch, IdeaTriageRequest, NewIdea } from '@/lib/api/types'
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

/** One idea with its files, links, ticket state and cost. */
export function useIdea(id: number) {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.idea(repo, id), queryFn: () => api.getIdea(repo, id) })
}

export function useBriefVersions(id: number, enabled: boolean, count: number) {
  const repo = useRepoId()
  return useQuery({ queryKey: [...qk.idea(repo, id), 'brief-versions', count], queryFn: () => api.ideaBriefVersions(repo, id), enabled })
}

/** Run `fn` on the idea, then refresh it and the list (the idea key is under the list key, so one invalidate does both). */
function useIdeaMutation<V>(fn: (repo: string, v: V) => Promise<unknown>) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: V) => fn(repo, v),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.ideas(repo) }),
  })
}

export const useSaveBrief = (id: number) => useIdeaMutation((repo, text: string) => api.saveIdeaBrief(repo, id, text))
export const useRestoreBrief = (id: number) => useIdeaMutation((repo, version: number) => api.restoreIdeaBrief(repo, id, version))
export const useCloseIdea = (id: number) => useIdeaMutation((repo, reason: string) => api.closeIdea(repo, id, reason))
export const useReopenIdea = (id: number) => useIdeaMutation((repo, _v: void) => api.reopenIdea(repo, id))
export const useAddLink = (id: number) => useIdeaMutation((repo, v: { kind: IdeaLinkKind; target: string }) => api.addIdeaLink(repo, id, v.kind, v.target))
export const useDeleteLink = (id: number) => useIdeaMutation((repo, linkId: number) => api.deleteIdeaLink(repo, id, linkId))
export const useUploadFile = (id: number) => useIdeaMutation((repo, file: File) => api.uploadIdeaFile(repo, id, file))
export const useDeleteFile = (id: number) => useIdeaMutation((repo, fileId: number) => api.deleteIdeaFile(repo, id, fileId))
export const useAddNote = (id: number) => useIdeaMutation((repo, text: string) => api.addIdeaNote(repo, id, text))

/** The Move to Triage draft: no GitHub call and nothing stored. `split` asks for the AI split (it costs a few cents, so
 *  only when the person picks Several tickets); each answer is kept for the whole time the dialog is open. */
export function useTriagePreview(id: number, split: boolean, enabled = true) {
  const repo = useRepoId()
  return useQuery({
    queryKey: ['idea-triage-preview', repo, id, split],
    queryFn: () => api.previewIdeaTriage(repo, id, split),
    enabled,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  })
}

/** Create the issue(s). A failure leaves everything as it was (the dialog keeps its form and offers Try again). */
export function useCreateTriage(id: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: IdeaTriageRequest) => api.triageIdea(repo, id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.ideas(repo) })
      void qc.invalidateQueries({ queryKey: ['triage'] })
    },
  })
}
