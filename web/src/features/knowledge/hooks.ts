import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type { KnowledgeItem, KnowledgeView, UpdateKnowledgeRequest } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { applyPatch, recount } from './lib'

export function useKnowledge() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.knowledge(repo), queryFn: () => api.getKnowledge(repo) })
}

export function useProfile() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.profile(repo), queryFn: () => api.getProfile(repo) })
}

const errMsg = (e: unknown) => (e instanceof Error ? e.message : undefined)

interface Ctx { prev: KnowledgeView | undefined }

/**
 * Edit / approve / reject with optimistic updates on the cached inbox. A failure rolls the cache back and toasts;
 * a 409 (the item changed under us) just refreshes.
 */
export function useKnowledgeActions() {
  const repo = useRepoId()
  const qc = useQueryClient()
  const key = qk.knowledge(repo)
  // one queue per repo: the server handles requests concurrently, so a quick destination flip and flip back (or an
  // edit followed by Approve) must reach it in order, or the last click can lose
  const scope = { id: `knowledge:${repo}` }
  const mutationKey = ['knowledge', repo]

  const optimistic = async (id: string, change: (i: KnowledgeItem) => KnowledgeItem): Promise<Ctx> => {
    await qc.cancelQueries({ queryKey: key })
    const prev = qc.getQueryData<KnowledgeView>(key)
    if (prev) {
      const items = prev.items.map((i) => (i.id === id ? change(i) : i))
      qc.setQueryData<KnowledgeView>(key, { ...prev, items, counts: recount(items, prev.counts) })
    }
    return { prev }
  }
  const rollback = (ctx: Ctx | undefined) => { if (ctx?.prev) qc.setQueryData(key, ctx.prev) }
  const settle = () => {
    // refetch once the queue is empty: an earlier response must not paint over a later optimistic change
    if (qc.isMutating({ mutationKey }) > 1) return
    void qc.invalidateQueries({ queryKey: key })
    void qc.invalidateQueries({ queryKey: qk.repos }) // the nav badge
  }
  const fail = (e: unknown, title: string) => {
    if (e instanceof HttpError && e.status === 409) toast.info('This item changed', { description: 'It was updated elsewhere, so the list was refreshed.' })
    else toast.error(title, { description: errMsg(e) })
  }

  const update = useMutation<KnowledgeItem, unknown, { id: string; patch: UpdateKnowledgeRequest }, Ctx>({
    mutationKey, scope,
    mutationFn: ({ id, patch }) => api.updateKnowledge(repo, id, patch),
    onMutate: ({ id, patch }) => optimistic(id, (i) => applyPatch(i, patch)),
    onError: (e, _v, ctx) => { rollback(ctx); fail(e, 'Could not save the change') },
    onSettled: settle,
  })

  const approve = useMutation<KnowledgeItem, unknown, KnowledgeItem, Ctx>({
    mutationKey, scope,
    mutationFn: (item) => api.approveKnowledge(repo, item.id),
    // memory notes are written on approval, CLAUDE.md notes wait for the PR
    onMutate: (item) => optimistic(item.id, (i) => ({ ...i, status: i.destination === 'memory' ? 'applied' : 'approved', error: null })),
    onSuccess: (item) => {
      if (item.status === 'failed') toast.error('Could not write the memory note', { description: item.error ?? undefined })
      else if (item.destination === 'claude_md') toast.success('Approved', { description: 'It goes into the next CLAUDE.md pull request.' })
      else toast.success('Saved to memory')
    },
    onError: (e, _v, ctx) => { rollback(ctx); fail(e, 'Could not approve') },
    onSettled: settle,
  })

  const reject = useMutation<KnowledgeItem, unknown, KnowledgeItem, Ctx>({
    mutationKey, scope,
    mutationFn: (item) => api.rejectKnowledge(repo, item.id),
    onMutate: (item) => optimistic(item.id, (i) => ({ ...i, status: 'rejected' })),
    onError: (e, _v, ctx) => { rollback(ctx); fail(e, 'Could not reject') },
    onSettled: settle,
  })

  const openPr = useMutation({
    mutationKey, scope,
    mutationFn: () => api.openClaudeMdPr(repo),
    onSuccess: (res) => {
      toast.success('Pull request opened', { description: `#${res.pr.number} · ${res.items.length} ${res.items.length === 1 ? 'note' : 'notes'}` })
    },
    onError: (e) => {
      if (e instanceof HttpError && e.status === 409) toast.info('Nothing to send', { description: 'There are no approved CLAUDE.md notes.' })
      else toast.error('Could not open the pull request', { description: errMsg(e) })
    },
    onSettled: settle,
  })

  return { update, approve, reject, openPr }
}

/** Re-verify (profile only) or explore again (full run). */
export function useExploreActions() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (mode: 'verify' | 'full') => api.explore(repo, { mode }),
    onSuccess: (_run, mode) => {
      toast.success(mode === 'verify' ? 'Re-verifying how this repo runs' : 'Exploring the repo', {
        description: mode === 'verify' ? 'Install and checks run on a clean copy of the base branch.' : 'The draft workflow appears when the run finishes.',
      })
    },
    onError: (e, mode) => toast.error(mode === 'verify' ? 'Could not start verification' : 'Could not start the explorer', { description: errMsg(e) }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.profile(repo) })
      void qc.invalidateQueries({ queryKey: qk.runsAll(repo) })
      void qc.invalidateQueries({ queryKey: qk.repos })
    },
  })
}
