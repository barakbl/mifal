import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { GrillDepth, GrillRound, IdeaGrillFinishReq } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** Every hook here is a click's mutation or a plain GET: nothing in this file starts a model call by itself. */
const aiKey = (repo: string, id: number, what: string) => [...qk.idea(repo, id), what] as const

export function useEstimates() {
  const repo = useRepoId()
  return useQuery({ queryKey: ['repo', repo, 'idea-ai-estimates'], queryFn: () => api.ideaAiEstimates(repo), staleTime: Infinity })
}

/** After a call the idea (its total cost, its brief) and the list are read again. */
function useRefreshIdea(id: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return () => {
    void qc.invalidateQueries({ queryKey: qk.idea(repo, id), exact: true })
    void qc.invalidateQueries({ queryKey: qk.ideas(repo), exact: true })
    void qc.invalidateQueries({ queryKey: aiKey(repo, id, 'brief-versions') })
  }
}

export function useGrillQuestions(id: number) {
  const repo = useRepoId()
  const refresh = useRefreshIdea(id)
  return useMutation({
    mutationFn: (v: { depth: GrillDepth; rounds: GrillRound[] }) => api.ideaGrillQuestions(repo, id, v.depth, v.rounds),
    onSettled: refresh,
  })
}

export function useGrillFinish(id: number) {
  const repo = useRepoId()
  const refresh = useRefreshIdea(id)
  return useMutation({ mutationFn: (v: IdeaGrillFinishReq) => api.ideaGrillFinish(repo, id, v), onSettled: refresh })
}

export function useLastReview(id: number) {
  const repo = useRepoId()
  return useQuery({ queryKey: aiKey(repo, id, 'review'), queryFn: () => api.ideaLastReview(repo, id) })
}

export function useRunReview(id: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const refresh = useRefreshIdea(id)
  return useMutation({
    mutationFn: () => api.ideaRunReview(repo, id),
    onSuccess: (r) => qc.setQueryData(aiKey(repo, id, 'review'), r),
    onSettled: refresh,
  })
}

export function useApplyReview(id: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const refresh = useRefreshIdea(id)
  return useMutation({
    mutationFn: (ids: string[]) => api.ideaApplyReview(repo, id, ids),
    onSuccess: (r) => qc.setQueryData(aiKey(repo, id, 'review'), r),
    onSettled: refresh,
  })
}

export function useIdeaChat(id: number) {
  const repo = useRepoId()
  return useQuery({ queryKey: aiKey(repo, id, 'chat'), queryFn: () => api.ideaChat(repo, id) })
}

export function useSendChat(id: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const refresh = useRefreshIdea(id)
  return useMutation({
    mutationFn: (text: string) => api.sendIdeaChat(repo, id, text),
    onSuccess: (s) => qc.setQueryData(aiKey(repo, id, 'chat'), s),
    onSettled: refresh,
  })
}

/** Accepting is the only way a chat edit reaches the brief; the brief and its versions are read again. */
export function useDecideProposal(id: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const refresh = useRefreshIdea(id)
  return useMutation({
    mutationFn: (v: { messageId: number; verdict: 'accept' | 'reject' }) => api.decideIdeaProposal(repo, id, v.messageId, v.verdict),
    onSuccess: (s) => qc.setQueryData(aiKey(repo, id, 'chat'), s),
    onSettled: refresh,
  })
}

export function useAsk() {
  const repo = useRepoId()
  return useMutation({ mutationFn: (question: string) => api.askIdeas(repo, question) })
}
