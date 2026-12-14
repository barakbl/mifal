import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type { BrainAskChat, BrainMap, BrainMapPosition, BrainApproveRequest, BrainRefusal, BrainRetiredNote } from '@/lib/api/types'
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

/** One repo's notes as boxes (docs/brain.md, Map). */
export function useBrainMap(enabled = true, scope: 'repo' | 'whole' = 'repo') {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.brainMap(repo, scope), queryFn: () => api.getBrainMap(repo, scope), enabled })
}

/** One note for the side panel: text, usage, history and links.  */
export function useBrainNote(id: string | null) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.brainNote(repo, id ?? ''), queryFn: () => api.getBrainNote(repo, id ?? ''), enabled: !!id,
    retry: false, // a 404 means the note is gone; any other error has a Retry button
  })
}

/** "Re-check now": queue the note for the librarian. */
export function useRecheckNote() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.recheckBrainNote(repo, id),
    onSuccess: (_r, id) => {
      void qc.invalidateQueries({ queryKey: qk.brainNote(repo, id) })
      void qc.invalidateQueries({ queryKey: qk.brainMap(repo) })
    },
    onError: (e) => toast.error('Could not queue the re-check', { description: errMsg(e) }),
  })
}

/** One note for the side panel: text, usage, history and links.  */
export function useBrainNote(id: string | null) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.brainNote(repo, id ?? ''), queryFn: () => api.getBrainNote(repo, id ?? ''), enabled: !!id,
    retry: false, // a 404 means the note is gone; any other error has a Retry button
  })
}

/** "Re-check now": queue the note for the librarian. */
export function useRecheckNote() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.recheckBrainNote(repo, id),
    onSuccess: (_r, id) => {
      void qc.invalidateQueries({ queryKey: qk.brainNote(repo, id) })
      void qc.invalidateQueries({ queryKey: qk.brainMap(repo) })
    },
    onError: (e) => toast.error('Could not queue the re-check', { description: errMsg(e) }),
  })
}

/** One note for the side panel: text, usage, history and links.  */
export function useBrainNote(id: string | null) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.brainNote(repo, id ?? ''), queryFn: () => api.getBrainNote(repo, id ?? ''), enabled: !!id,
    retry: false, // a 404 means the note is gone; any other error has a Retry button
  })
}

/** "Re-check now": queue the note for the librarian. */
export function useRecheckNote() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.recheckBrainNote(repo, id),
    onSuccess: (_r, id) => {
      void qc.invalidateQueries({ queryKey: qk.brainNote(repo, id) })
      void qc.invalidateQueries({ queryKey: qk.brainMap(repo) })
    },
    onError: (e) => toast.error('Could not queue the re-check', { description: errMsg(e) }),
  })
}

/** Remember dragged boxes (null forgets one). The cache changes at once; a failed save puts the server's answer back. */
export function useSaveMapPositions() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (positions: Record<string, BrainMapPosition | null>) => api.putBrainMapPositions(repo, positions),
    onMutate: (positions) => {
      qc.setQueryData<BrainMap>(qk.brainMap(repo), (old) => {
        if (!old) return old
        const merged = { ...old.positions }
        for (const [id, pos] of Object.entries(positions)) {
          if (pos) merged[id] = pos
          else delete merged[id]
        }
        return { ...old, positions: merged }
      })
    },
    onError: (e) => {
      toast.error('Could not save the box position', { description: errMsg(e) })
      void qc.invalidateQueries({ queryKey: qk.brainMap(repo) })
    },
  })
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
    mutationFn: (note: BrainRetiredNote) => api.restoreNote(repo, note.id),
    onSuccess: (_r, note) => {
      const folder = note.restore_to.includes('/') ? note.restore_to.slice(0, note.restore_to.lastIndexOf('/')) : ''
      toast.success('Note restored', { description: folder ? `Back in ${folder} and in the index.` : 'Back in its folder and in the index.' })
    },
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
    mutationFn: (v: { id: string; title: string }) => api.dropCandidate(repo, v.id),
    // no undo: the server forgets a dropped learning, so the toast says which one went
    onSuccess: (_r, v) => toast.success(`Dropped “${v.title}”`, { description: 'It is forgotten; it cannot be brought back.' }),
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
        // nothing_approved: CLAUDE.md already has every team note. Other 409s (pr_already_open, github_not_configured) are real errors.
        if (e instanceof HttpError && e.status === 409 && reason === 'nothing_approved') return null
        throw e
      }
    },
    onSuccess: (res) => {
      if (res) toast.success('Pull request opened', { description: `#${res.pr.number} · ${res.items.length} ${res.items.length === 1 ? 'note' : 'notes'}` })
      else toast.info('Nothing new for CLAUDE.md', { description: 'CLAUDE.md already has every team note' })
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

/** The kept chat of one note (Ask about this note). */
export function useBrainAsk(id: string) {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.brainAsk(repo, id), queryFn: () => api.getBrainAsk(repo, id), retry: false })
}

/** One question. The question shows at once with the typing bubble; a failure leaves the question for Retry. */
export function useAskNote(id: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (question: string) => api.askBrainNote(repo, id, question),
    onSuccess: (chat) => qc.setQueryData<BrainAskChat>(qk.brainAsk(repo, id), chat),
  })
}

/** "Propose fix": the proposed text goes to the vault's pending diff. */
export function useProposeFix(id: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (index: number) => api.proposeBrainFix(repo, id, index),
    onSuccess: (chat) => {
      qc.setQueryData<BrainAskChat>(qk.brainAsk(repo, id), chat)
      void qc.invalidateQueries({ queryKey: qk.brain(repo), exact: true }) // the pending diff, not the chats
      void qc.invalidateQueries({ queryKey: qk.brainNote(repo, id) })
      toast.success('Sent to the pending diff', { description: 'Approve it on the Notes tab.' })
    },
    onError: (e) => toast.error('Could not propose the fix', { description: errMsg(e) }),
  })
}
