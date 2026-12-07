import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type {
  AddPinRequest, BriefState, ChatState, DesignOptionState, PatchPinRequest, Pin, SaveBriefRequest, StudioState,
} from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** The studio of issue `number`: stage, budget, jobs and demo options. Polled while the run is parked (jobs end by themselves). */
export function useDesign(number: number, enabled = true) {
  const repo = useRepoId()
  return useQuery<StudioState>({
    queryKey: qk.design(repo, number),
    queryFn: () => api.getDesign(repo, number),
    enabled: enabled && Number.isInteger(number) && number > 0,
    refetchInterval: (q) => (q.state.data?.status === 'waiting' ? 5_000 : false),
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
}

/** Raise the run budget; the studio state in the cache is replaced by the answer. */
export function useRaiseBudget(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (usd: number) => api.raiseDesignBudget(repo, number, usd),
    onSuccess: (state) => {
      qc.setQueryData(qk.design(repo, number), state)
      toast.success(`Run budget raised to $${state.budget_usd.toFixed(2)}`)
    },
  })
}

/** "Close design": ends the parked run creating nothing (the issue is closed). */
export function useCloseDesign(number: number, onClosed: () => void) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.closeReview(repo, number, { note: 'Design closed from mifal: nothing was created' }),
    onSuccess: () => {
      toast.success(`Design closed: #${number} ended, nothing was created`)
      void qc.invalidateQueries({ queryKey: ['repo', repo] })
      onClosed()
    },
    onError: (e) => toast.error('Could not close the design', { description: e instanceof Error ? e.message : undefined }),
  })
}

/** The Design brief of the parked run (markdown with fixed sections). */
export function useBrief(number: number, enabled = true) {
  const repo = useRepoId()
  return useQuery<BriefState>({
    queryKey: qk.brief(repo, number),
    queryFn: () => api.getBrief(repo, number),
    enabled: enabled && Number.isInteger(number) && number > 0,
  })
}

export function useSaveBrief(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SaveBriefRequest) => api.saveBrief(repo, number, body),
    onSuccess: (state) => qc.setQueryData(qk.brief(repo, number), state),
    onError: (e) => toast.error('Could not save the brief', { description: e instanceof Error ? e.message : undefined }),
  })
}

/** "Approve brief": saves design/brief.md and posts (or updates) the comment on the issue. */
export function useApproveBrief(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SaveBriefRequest) => api.approveBrief(repo, number, body),
    onSuccess: (state) => {
      qc.setQueryData(qk.brief(repo, number), state)
      toast.success('Brief approved and posted on the issue')
    },
    onError: (e) => toast.error('Could not approve the brief', { description: e instanceof Error ? e.message : undefined }),
  })
}

// -- demos: build, pins, chat, change requests, versions --------------------------------------------------------------

const errText = (e: unknown) => (e instanceof Error ? e.message : undefined)

/** One demo option: versions, the running build / apply job (polled while there is one), brief edits waiting. */
export function useDesignOption(number: number, option: string, enabled = true) {
  const repo = useRepoId()
  return useQuery<DesignOptionState>({
    queryKey: qk.designOption(repo, number, option),
    queryFn: () => api.getDesignOption(repo, number, option),
    enabled: enabled && Number.isInteger(number) && number > 0,
    refetchInterval: (q) => (q.state.data?.building ? 3_000 : false),
    retry: false,
  })
}

/** After a build / apply / restore the studio (its option list and jobs) and the option are stale. */
function useRefreshDesign(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: qk.design(repo, number) })
}

export function useBuildOption(number: number, option: string) {
  const repo = useRepoId()
  const refresh = useRefreshDesign(number)
  return useMutation({
    mutationFn: () => api.buildDesignOption(repo, number, option),
    onSuccess: () => void refresh(),
    onError: (e) => toast.error('Could not start the build', { description: errText(e) }),
  })
}

export function useApplyChanges(number: number, option: string) {
  const repo = useRepoId()
  const refresh = useRefreshDesign(number)
  return useMutation({
    mutationFn: (version: string) => api.applyDesignChanges(repo, number, option, { version }),
    onSuccess: () => void refresh(),
    onError: (e) => toast.error('Could not apply the changes', { description: errText(e) }),
  })
}

export function useRestoreVersion(number: number, option: string, onRestored: (version: string) => void) {
  const repo = useRepoId()
  const refresh = useRefreshDesign(number)
  return useMutation({
    mutationFn: (version: string) => api.restoreDesignVersion(repo, number, option, version),
    onSuccess: (v) => {
      toast.success(`Restored as ${v.id}`)
      void refresh()
      onRestored(v.id)
    },
    onError: (e) => toast.error('Could not restore the version', { description: errText(e) }),
  })
}

export function usePins(number: number, option: string, version: string) {
  const repo = useRepoId()
  return useQuery<Pin[]>({
    queryKey: qk.pins(repo, number, option, version),
    queryFn: () => api.listPins(repo, number, option, version),
    retry: false,
  })
}

export function useAddPin(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: AddPinRequest) => api.addPin(repo, number, option, version, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, version) }),
    onError: (e) => toast.error('Could not add the pin', { description: errText(e) }),
  })
}

export function usePatchPin(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: PatchPinRequest }) => api.patchPin(repo, number, option, version, id, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, version) }),
    onError: (e) => toast.error('Could not change the pin', { description: errText(e) }),
  })
}

export function useDesignChat(number: number, option: string, version: string) {
  const repo = useRepoId()
  return useQuery<ChatState>({
    queryKey: qk.chat(repo, number, option, version),
    queryFn: () => api.getDesignChat(repo, number, option, version),
    retry: false,
  })
}

/** Send a message; the answer is the whole conversation, so the cache is replaced by it. */
export function useSendChat(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (text: string) => api.sendDesignChat(repo, number, option, version, text),
    onSuccess: (state) => {
      qc.setQueryData(qk.chat(repo, number, option, version), state)
      void qc.invalidateQueries({ queryKey: qk.design(repo, number) }) // the reply cost something
    },
    onError: (e) => toast.error('Could not send the message', { description: errText(e) }),
  })
}
