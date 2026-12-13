import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type { BrainApproveRequest, BrainRefusal } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

export function useProfile() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.profile(repo), queryFn: () => api.getProfile(repo) })
}

/** Accept or dismiss the new per-part version of a check script the owner edited, or the coverage notice (#797). */
export function useCoverageActions() {
  const repo = useRepoId()
  const qc = useQueryClient()
  const settle = () => {
    void qc.invalidateQueries({ queryKey: qk.profile(repo) })
    void qc.invalidateQueries({ queryKey: qk.attention })
  }
  const accept = useMutation({
    mutationFn: (id: string) => api.acceptCheckUpdate(repo, id),
    onSuccess: () => toast.success('Check updated', { description: 'The new version covers every part of the repo.' }),
    onError: (e) => toast.error('Could not update the check', { description: errMsg(e) }),
    onSettled: settle,
  })
  const dismiss = useMutation({
    mutationFn: (id: string) => api.dismissCheckUpdate(repo, id),
    onSuccess: () => toast.success('Kept your version'),
    onError: (e) => toast.error('Could not dismiss', { description: errMsg(e) }),
    onSettled: settle,
  })
  const dismissNotice = useMutation({
    mutationFn: () => api.dismissCoverageNotice(repo),
    onError: (e) => toast.error('Could not dismiss', { description: errMsg(e) }),
    onSettled: settle,
  })
  return { accept, dismiss, dismissNotice }
}

const errMsg = (e: unknown) => (e instanceof Error ? e.message : undefined)

export function useBrain() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.brain(repo), queryFn: () => api.getBrain(repo) })
}

/** The notes moved to `retired/`; only fetched while the "Retired" filter is on. */
export function useRetiredNotes(enabled: boolean) {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.brainRetired(repo), queryFn: () => api.getRetiredNotes(repo), enabled })
}

/** Approve (partial), reject, "Run librarian" and promote team notes to CLAUDE.md. */
export function useBrainActions() {
  const repo = useRepoId()
  const qc = useQueryClient()
  const settle = () => {
    void qc.invalidateQueries({ queryKey: qk.brain(repo) })
    void qc.invalidateQueries({ queryKey: qk.knowledge(repo) })
    void qc.invalidateQueries({ queryKey: qk.repos })
  }
  const approve = useMutation({
    mutationFn: (body: BrainApproveRequest) => api.approveBrain(repo, body),
    onSuccess: (_v, body) => toast.success('Brain updated', { description: `${body.accepted.length} ${body.accepted.length === 1 ? 'note' : 'notes'} merged.` }),
    onError: (e) => {
      if (e instanceof HttpError && e.status === 409) toast.info('Nothing to approve', { description: 'The pending changes were already handled.' })
      else toast.error('Could not approve', { description: errMsg(e) })
    },
    onSettled: settle,
  })
  const reject = useMutation({
    mutationFn: () => api.rejectBrain(repo),
    onSuccess: () => toast.success('Pending changes discarded'),
    onError: (e) => toast.error('Could not discard', { description: errMsg(e) }),
    onSettled: settle,
  })
  const removeMerged = useMutation({
    mutationFn: (v: { id: string; refusal: BrainRefusal }) => api.removeAutoMerged(repo, v.id, v.refusal),
    onSuccess: () => toast.success('Note removed', { description: 'Your reason is kept for the librarian.' }),
    onError: (e) => {
      if (e instanceof HttpError && e.status === 409) toast.error('The note changed after it merged', { description: 'Edit or remove it by hand in the vault.' })
      else toast.error('Could not remove the note', { description: errMsg(e) })
    },
    onSettled: settle,
  })
  const restore = useMutation({
    mutationFn: (id: string) => api.restoreNote(repo, id),
    onSuccess: () => toast.success('Note restored', { description: 'It is back in its folder and in the index.' }),
    onError: (e) => {
      if (e instanceof HttpError && e.status === 409) toast.error('Could not restore the note', { description: 'A note already has its old name.' })
      else toast.error('Could not restore the note', { description: errMsg(e) })
    },
    onSettled: settle, // `brain` is the prefix of the retired list too
  })
  const keepCandidate = useMutation({
    mutationFn: (id: string) => api.keepCandidate(repo, id),
    onSuccess: () => toast.success('Kept', { description: 'The librarian turns it into a note for you to approve.' }),
    onError: (e) => {
      if (e instanceof HttpError && e.status === 404) toast.info('Already handled', { description: 'This learning is no longer waiting.' })
      else toast.error('Could not keep the learning', { description: errMsg(e) })
    },
    onSettled: settle,
  })
  const dropCandidate = useMutation({
    mutationFn: (id: string) => api.dropCandidate(repo, id),
    onSuccess: () => toast.success('Dropped'),
    onError: (e) => toast.error('Could not drop the learning', { description: errMsg(e) }),
    onSettled: settle,
  })
  const update = useMutation({
    mutationFn: () => api.updateBrain(repo),
    onSuccess: (r) => {
      if (r.started) toast.success('The librarian is running', { description: 'New notes show up here for review when it finishes.' })
      else if (r.reason) toast.info('Nothing for the librarian to do', { description: r.reason })
      else toast.info('The librarian is already running')
    },
    onError: (e) => toast.error('Could not update the brain', { description: errMsg(e) }),
    onSettled: settle,
  })
  const promote = useMutation({
    mutationFn: async () => {
      try {
        return await api.openClaudeMdPr(repo)
      } catch (e) {
        const reason = e instanceof HttpError && e.body && typeof e.body === 'object' ? (e.body as { reason?: string }).reason : undefined
        // nothing_approved: no team notes CLAUDE.md lacks (pr_already_open is a real error with the PR link)
        if (e instanceof HttpError && e.status === 409 && reason !== 'pr_already_open') return null
        throw e
      }
    },
    onSuccess: (res) => {
      if (res) toast.success('Pull request opened', { description: `#${res.pr.number} · ${res.items.length} ${res.items.length === 1 ? 'note' : 'notes'}` })
      else toast.info('No team notes', { description: 'Mark a note as a team note and it will be offered once CLAUDE.md lacks it.' })
    },
    onError: (e) => toast.error('Could not open the pull request', { description: errMsg(e) }),
    onSettled: settle,
  })
  return { approve, reject, removeMerged, restore, update, promote, keepCandidate, dropCandidate }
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
