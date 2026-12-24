import { useEffect, useRef, useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, designUrl, HttpError, qk } from '@/lib/api/client'
import type {
  AddPinRequest, ApproveScreenExtra, JobTracePage, BriefState, BulkDecisionRequest, ChatState, DecisionRequest, DesignOptionState, DesignProfileState, FinishGate, ScreensState, ShotOverrideRequest, FinishRequest, FinishResult, RestatedCheck, SplitCheck,
  PatchPinRequest, Pin, PublishedDemo, PublishedList, PublishSettingsView, ReviewState, SaveAnswersRequest, SaveBriefRequest, ShotsState, SplitProposal, StudioState, BringFrom, ChatElement, DirectionDraft, OptionsPlan, ReviewImport,
} from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { unreachedChanges } from './pins'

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

/** Answers to the open questions: written into the brief; the finish gate (open questions) is read again. */
export function useSaveAnswers(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SaveAnswersRequest) => api.saveAnswers(repo, number, body),
    onSuccess: (state) => {
      qc.setQueryData(qk.brief(repo, number), state)
      void qc.invalidateQueries({ predicate: (q) => q.queryKey.includes('finish-gate') && q.queryKey[3] === number })
    },
    onError: (e) => toast.error('Could not save the answers', { description: errText(e) }),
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
    refetchInterval: (q) => (q.state.data?.building || q.state.data?.finishing ? 3_000 : false),
    retry: false,
  })
}

/** The steps a running studio job took (#663): polled while it runs; `enabled` is off for a finished job. */
export function useJobTrace(number: number, jobId: string, running: boolean) {
  const repo = useRepoId()
  return useQuery<JobTracePage>({
    queryKey: qk.designJobTrace(repo, number, jobId),
    queryFn: () => api.getJobTrace(repo, number, jobId),
    enabled: Number.isInteger(number) && number > 0,
    refetchInterval: running ? 3_000 : false,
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

/** An Apply that stopped because approved changes are about approved screens: the screens to ask about reopening (#1412). */
export interface ReopenAsk { version: string; screens: string[] }

const frozenScreens = (e: unknown): string[] | null => {
  if (!(e instanceof HttpError) || e.status !== 409) return null
  const b = e.body as { reason?: string; screens?: unknown } | null
  return b?.reason === 'screen_frozen' && Array.isArray(b.screens) && b.screens.length > 0 ? b.screens.map(String) : null
}

/**
 * Apply the approved changes. A 409 `screen_frozen` is no error: `ask` holds the approved screens the changes are about, the page
 * asks "Reopen them and apply?", and `confirmReopen` sends the Apply again with those screens in `reopen`.
 */
export function useApplyChanges(number: number, option: string) {
  const repo = useRepoId()
  const refresh = useRefreshDesign(number)
  const [ask, setAsk] = useState<ReopenAsk | null>(null)
  const m = useMutation({
    mutationFn: (v: string | { version: string; reopen: string[] }) => {
      const { version, reopen } = typeof v === 'string' ? { version: v, reopen: [] } : v
      return api.applyDesignChanges(repo, number, option, reopen.length > 0 ? { version, reopen } : { version })
    },
    onSuccess: () => { setAsk(null); void refresh() },
    onError: (e, v) => {
      const screens = frozenScreens(e)
      if (screens) setAsk({ version: typeof v === 'string' ? v : v.version, screens })
      else toast.error('Could not apply the changes', { description: errText(e) })
    },
  })
  const { mutate } = m
  return {
    ...m, ask, cancelReopen: () => setAsk(null),
    confirmReopen: (options?: Parameters<typeof mutate>[1]) => { if (ask) mutate({ version: ask.version, reopen: ask.screens }, options) },
  }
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

export function usePins(number: number, option: string, version: string, enabled = true) {
  const repo = useRepoId()
  return useQuery<Pin[]>({
    queryKey: qk.pins(repo, number, option, version),
    queryFn: () => api.listPins(repo, number, option, version),
    enabled,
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

/** "Ask the designer" on states no screenshot reached: one approved change per screen on the latest version, which the next Apply fixes.
 * Approved screens are left out (Apply refuses a change on a frozen screen) and so is a change that is already on the list. */
export function useAskDesignerFix(number: number, option: string, latest: string, onDone?: () => void) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const refresh = () => qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, latest) })
  return useMutation({
    mutationFn: async (names: string[]) => {
      const [screens, pins] = await Promise.all([api.getScreens(repo, number, option), api.listPins(repo, number, option, latest)])
      const frozen = new Set((screens?.screens ?? []).filter((s) => s.status === 'approved').map((s) => s.screen))
      const open = new Set((pins ?? []).filter((p) => p.status === 'approved' && !p.applied_in).map((p) => p.text))
      const left = names.filter((n) => !frozen.has(n.split(' · ')[0]))
      const reqs = (names.length > 0 && left.length === 0 ? [] : unreachedChanges(left)).filter((r) => !open.has(r.text))
      let added = 0
      try {
        for (const req of reqs) { await api.addPin(repo, number, option, latest, req); added += 1 }
      } catch (e) {
        throw new Error(`${errText(e)}${added > 0 ? ` (${added} of ${reqs.length} changes were added; ask again for the rest)` : ''}`)
      }
      return added
    },
    onSuccess: (added) => {
      void refresh()
      if (added === 0) toast.info('Nothing new to add', { description: 'The changes for these states are already on the list, or their screens are approved.' })
      else toast.success('Added to the next Apply', { description: 'Apply it from the Refine step: the designer can edit the files.' })
      onDone?.()
    },
    onError: (e) => {
      void refresh()
      toast.error('Could not add the change', { description: errText(e) })
    },
  })
}

/** "Add to changes" on a chat suggestion: a `proposed` item from the (edited) line; the message then shows it as added. */
export function useAddSuggestion(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: AddPinRequest) => api.addPin(repo, number, option, version, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.chat(repo, number, option, version) })
    },
    onError: (e) => toast.error('Could not add the change', { description: errText(e) }),
  })
}

export function usePatchPin(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: PatchPinRequest }) => api.patchPin(repo, number, option, version, id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.screens(repo, number, option) }) // a chosen screen moves a change onto a screen's open items
    },
    onError: (e) => toast.error('Could not change the pin', { description: errText(e) }),
  })
}

/** Load a tester's review (#1095): the import, with the agent's proposed changes now on the changes list. */
export function useImportReview(number: number, option: string, onDone: (imp: ReviewImport) => void) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (file: unknown) => api.importDesignReview(repo, number, file),
    onSuccess: (imp) => {
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number, 'option', option] })
      void qc.invalidateQueries({ queryKey: qk.design(repo, number) })
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number, 'review-imports'] })
      onDone(imp)
    },
  })
}

/** The reviews loaded for this design, so the chat can be reopened after a reload. */
export function useReviewImports(number: number, enabled = true) {
  const repo = useRepoId()
  return useQuery<ReviewImport[]>({
    queryKey: ['repo', repo, 'design', number, 'review-imports'],
    queryFn: () => api.listReviewImports(repo, number),
    enabled,
  })
}

/** The agent rewrites one proposed change after the person's reply. */
export function useRefineReviewChange(number: number, option: string, version: string, importId: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ pin, text }: { pin: string; text: string }) => api.refineReviewChange(repo, number, importId, pin, text),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.design(repo, number) })
    },
    onError: (e) => toast.error('Could not refine the change', { description: errText(e) }),
  })
}

export function useDesignChat(number: number, option: string, version: string, enabled = true) {
  const repo = useRepoId()
  return useQuery<ChatState>({
    queryKey: qk.chat(repo, number, option, version),
    queryFn: () => api.getDesignChat(repo, number, option, version),
    enabled,
    retry: false,
  })
}

/** Send a message; the answer is the whole conversation, so the cache is replaced by it. */
export function useSendChat(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ text, bring_from, element }: { text: string; bring_from?: BringFrom; element?: ChatElement }) =>
      api.sendDesignChat(repo, number, option, version, text, bring_from, element),
    onSuccess: (state) => {
      qc.setQueryData(qk.chat(repo, number, option, version), state)
      void qc.invalidateQueries({ queryKey: qk.design(repo, number) }) // the reply cost something
    },
    onError: (e) => toast.error('Could not send the message', { description: errText(e) }),
  })
}

// -- screenshots, review and the finish gate --------------------------------------------------------------------------

/** The screenshots of one version; polled (3 s) while they are being taken. */
export function useShots(number: number, option: string, version: string, enabled = true) {
  const repo = useRepoId()
  return useQuery<ShotsState>({
    queryKey: qk.shots(repo, number, option, version),
    queryFn: () => api.getDesignShots(repo, number, option, version),
    enabled,
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 3_000 : false),
    retry: false,
  })
}

export function useTakeShots(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.takeDesignShots(repo, number, option, version),
    onSuccess: (state) => {
      qc.setQueryData(qk.shots(repo, number, option, version), state)
      void qc.invalidateQueries({ queryKey: qk.screens(repo, number, option) }) // the Approve step shows "taking the screenshots"
    },
    onError: (e) => toast.error('Could not take the screenshots', { description: errText(e) }),
  })
}

/** The newest review of one version with its findings and the finish gate; polled (3 s) while it runs. When it ends, the
 * pins, the gate and the costs are stale. */
export function useReview(number: number, option: string, version: string, enabled = true) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const q = useQuery<ReviewState>({
    queryKey: qk.review(repo, number, option, version),
    queryFn: () => api.getDesignReview(repo, number, option, version),
    enabled,
    refetchInterval: (query) => (query.state.data?.review?.status === 'running' || query.state.data?.shots.status === 'running' ? 3_000 : false),
    retry: false,
  })
  const status = q.data?.review?.status
  const was = useRef(status)
  useEffect(() => {
    if (was.current === 'running' && status !== 'running') {
      void qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.design(repo, number) })
      void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
    }
    was.current = status
  }, [status, qc, repo, number, option, version])
  return q
}

export function useStartReview(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.startDesignReview(repo, number, option, version),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.review(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
      void qc.invalidateQueries({ queryKey: qk.screens(repo, number, option) }) // the Approve step shows "the review is running"
    },
    onError: (e) => toast.error('Could not start the review', { description: errText(e) }),
  })
}

/** The "Auto review" switch: a review starts by itself after each Apply. Stored per design; every review answer carries it. */
export function useSetAutoReview(number: number, option: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (on: boolean) => api.putDesignSettings(repo, number, { auto_review: on }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number, 'option', option] }),
    onError: (e) => toast.error('Could not change the review setting', { description: errText(e) }),
  })
}

/** Does the version's demo open? A plain GET of its page: a 404 or 500 is "the demo did not load" (the frame cannot say). */
export function useDemoLoads(number: number, option: string, version: string, enabled = true) {
  const repo = useRepoId()
  return useQuery<boolean>({
    queryKey: [...qk.review(repo, number, option, version).slice(0, -1), 'demo-loads'],
    queryFn: async () => {
      const res = await fetch(designUrl(repo, number, option, version), { credentials: 'same-origin' })
      return res.ok
    },
    enabled,
    retry: false,
    staleTime: 30_000,
  })
}

/** Accept (the finding joins the next change request) or dismiss with a reason (written into the brief). */
export function useDecideFinding(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: DecisionRequest }) => api.decideFinding(repo, number, option, version, id, body),
    onSuccess: (_pin, vars) => {
      if (vars.body.action === 'reopen') toast.success(reopenToast(1))
      void qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.review(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
      void qc.invalidateQueries({ queryKey: qk.brief(repo, number) })
    },
    onError: (e) => toast.error('Could not save the decision', { description: errText(e) }),
  })
}

/** Say a state needs no screenshot (a reason) or take that back; the gate and the review are stale afterwards. */
export function useShotOverride(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ body, clear }: { body: ShotOverrideRequest; clear?: boolean }) =>
      clear ? api.clearShotOverride(repo, number, option, body) : api.setShotOverride(repo, number, option, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.review(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
      void qc.invalidateQueries({ queryKey: qk.screens(repo, number, option) })
      void qc.invalidateQueries({ queryKey: qk.designOption(repo, number, option) })
    },
    onError: (e) => toast.error('Could not save the override', { description: errText(e) }),
  })
}

/** Each screen of the brief: not reviewed, has open items, approved or not needed (#612). */
export function useScreens(number: number, option: string, enabled = true) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const q = useQuery<ScreensState>({
    queryKey: qk.screens(repo, number, option),
    queryFn: () => api.getScreens(repo, number, option),
    enabled: enabled && Number.isInteger(number) && number > 0,
    // faster while the screenshots are being taken or a review runs: Approve all turns on by itself when they end
    refetchInterval: (query) => (query.state.data?.shots_status === 'running' || query.state.data?.review_running ? 3_000 : 5_000),
    retry: false,
  })
  const working = q.data?.shots_status === 'running' || q.data?.review_running === true
  const was = useRef(working)
  const version = q.data?.version ?? ''
  useEffect(() => {
    if (was.current && !working) {
      // what was being taken or reviewed is there now: the gate, the review and the shots are stale
      void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
      if (version !== '') {
        void qc.invalidateQueries({ queryKey: qk.review(repo, number, option, version) })
        void qc.invalidateQueries({ queryKey: qk.shots(repo, number, option, version) })
      }
    }
    was.current = working
  }, [working, qc, repo, number, option, version])
  return q
}

/** Approve (freeze) or reopen one screen; the list, the review and the gate are stale afterwards. */
/** The server's answer when the open changes of a screen are not the list the owner saw (#1413). */
export const isChangesMoved = (e: unknown) =>
  e instanceof HttpError && typeof e.body === 'object' && e.body !== null && (e.body as { reason?: unknown }).reason === 'open_changes_changed'

export function useScreenApproval(number: number, option: string, opts: { quiet?: boolean } = {}) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const refreshAll = () => {
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number] })
    void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
  }
  return useMutation({
    mutationFn: ({ screen, reopen, extra }: { screen: string; reopen?: boolean; extra?: ApproveScreenExtra }) =>
      reopen ? api.reopenScreen(repo, number, option, screen) : api.approveScreen(repo, number, option, screen, extra),
    onSuccess: (data, vars) => {
      qc.setQueryData(qk.screens(repo, number, option), data)
      // dropping or carrying decided the screen's open changes: the changes list and the brief decisions moved
      if (vars.extra?.drop || vars.extra?.carry) void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number] })
      void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number, 'option', option] })
    },
    onError: (e) => {
      // the screenshots may have changed under the page: the cards and the buttons follow the new list
      void qc.invalidateQueries({ queryKey: qk.screens(repo, number, option) })
      if (isChangesMoved(e)) return refreshAll() // the dialog shows the list again; no generic toast
      if (!opts.quiet) toast.error('Could not change the screen', { description: errText(e) })
    },
  })
}

/** Give back what an approval dropped (the line "N changes were dropped" with Undo). */
export function useUndoDrop(number: number, option: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (batch: string) => api.undoDrop(repo, number, option, batch),
    onSuccess: (data) => {
      qc.setQueryData(qk.screens(repo, number, option), data)
      toast.success('The dropped changes are back and their screens are open again')
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number] })
      void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
    },
    onError: (e) => toast.error('Could not undo', { description: errText(e) }),
  })
}

const reopenToast = (n: number) => `Moved ${n} ${n === 1 ? 'change' : 'changes'} back to To decide`

/** Accept, dismiss (one reason) or carry to dev several findings in one request. */
export function useDecideFindings(number: number, option: string, version: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: BulkDecisionRequest) => api.decideFindings(repo, number, option, version, body),
    onSuccess: (res, body) => {
      if (body.action === 'reopen' && res.decided.length > 0) toast.success(reopenToast(res.decided.length))
      void qc.invalidateQueries({ queryKey: qk.pins(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.review(repo, number, option, version) })
      void qc.invalidateQueries({ queryKey: qk.finishGate(repo, number, option) })
      void qc.invalidateQueries({ queryKey: qk.brief(repo, number) })
      if (res.skipped.length > 0) toast.error(`${res.skipped.length} finding${res.skipped.length === 1 ? '' : 's'} could not be decided`, { description: res.skipped[0].error })
    },
    onError: (e) => toast.error('Could not save the decisions', { description: errText(e) }),
  })
}

/** Whether "Finish design" is enabled and what blocks it. */
export function useFinishGate(number: number, option: string, enabled = true) {
  const repo = useRepoId()
  return useQuery<FinishGate>({
    queryKey: qk.finishGate(repo, number, option),
    queryFn: () => api.getFinishGate(repo, number, option),
    enabled: enabled && Number.isInteger(number) && number > 0,
    refetchInterval: 5_000,
    retry: false,
  })
}

/** The repo's design profile; polled every 3 s while it is being made. */
export function useDesignProfile(repo: string) {
  return useQuery<DesignProfileState>({
    queryKey: qk.designProfile(repo),
    queryFn: () => api.getDesignProfile(repo),
    refetchInterval: (q) => (q.state.data?.running ? 3_000 : false),
  })
}

export function useRefreshDesignProfile(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.refreshDesignProfile(repo),
    onSuccess: (state) => qc.setQueryData(qk.designProfile(repo), state),
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not refresh the design profile'),
  })
}

export function useUploadProfileScreenshot(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (file: File) => api.uploadProfileScreenshot(repo, file),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.designProfile(repo) }),
    // no toast here: the caller uploads one file or several and reports once
  })
}

export function useDeleteProfileScreenshot(repo: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.deleteProfileScreenshot(repo, id),
    onSettled: () => qc.invalidateQueries({ queryKey: qk.designProfile(repo) }),
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not remove the screenshot'),
  })
}

// -- several options: the plan, the directions, parallel builds, pick and rebuild ----------------------------------------

/** The rounds of options and the picked one. Polled while a build runs (`busy`). */
export function useOptionsPlan(number: number, enabled = true, busy = false) {
  const repo = useRepoId()
  return useQuery<OptionsPlan>({
    queryKey: qk.optionsPlan(repo, number),
    queryFn: () => api.getOptionsPlan(repo, number),
    enabled: enabled && Number.isInteger(number) && number > 0,
    refetchInterval: busy ? 3_000 : false,
    retry: false,
  })
}

/** After a start / pick / rebuild the plan, the studio and every option are stale. */
function useRefreshOptions(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return () => Promise.all([
    qc.invalidateQueries({ queryKey: qk.design(repo, number) }),
    qc.invalidateQueries({ queryKey: qk.optionsPlan(repo, number) }),
  ])
}

/** A short job proposes `count` distinct directions; the person edits them before building. */
export function useProposeDirections(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (count: number) => api.proposeDirections(repo, number, count),
    onSettled: () => void qc.invalidateQueries({ queryKey: qk.design(repo, number) }), // the job cost something
    onError: (e) => toast.error('Could not propose directions', { description: errText(e) }),
  })
}

/** Build the options (the first time, or a fresh round from the brief with `rebuild`). */
export function useStartOptions(number: number, rebuild: boolean) {
  const repo = useRepoId()
  const refresh = useRefreshOptions(number)
  return useMutation({
    mutationFn: (options: DirectionDraft[]) => (rebuild ? api.rebuildOptions(repo, number, options) : api.startOptions(repo, number, options)),
    onSuccess: () => void refresh(),
    onError: (e) => toast.error(rebuild ? 'Could not rebuild the options' : 'Could not start the build', { description: errText(e) }),
  })
}

export function usePickOption(number: number) {
  const repo = useRepoId()
  const refresh = useRefreshOptions(number)
  return useMutation({
    mutationFn: (option: string) => api.pickOption(repo, number, option),
    onSuccess: () => void refresh(),
    onError: (e) => toast.error('Could not pick the option', { description: errText(e) }),
  })
}

// -- finish: the split editor and the hand-off -------------------------------------------------------------------

/** Ask for the proposed split (an agent job: it costs a little and takes a moment). */
export function useProposeSplit(number: number, option: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation<SplitProposal, Error>({
    mutationFn: () => api.proposeDesignSplit(repo, number, option),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.design(repo, number) }), // the job cost something
    onError: (e) => toast.error('Could not draft the tickets', { description: errText(e) }),
  })
}

/** #1150: the saved proposal of this option, read once when the dialog opens (a 404 is an error: there is none, ask the agent). */
export function useSavedSplit(number: number, option: string) {
  const repo = useRepoId()
  return useMutation<SplitProposal, Error>({ mutationFn: () => api.getDesignSplit(repo, number, option) })
}

/** #940: add the Spec review step to a workflow (a new version, active when the old one was). */
export function useAddSpecReview() {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation<{ version: number; changed: boolean }, Error, string>({
    mutationFn: (workflow) => api.addSpecReview(repo, workflow),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['repo', repo] }),
    onError: (e) => toast.error('Could not add the Spec review', { description: errText(e) }),
  })
}

/** Create the docs PR and the tickets; the run ends when everything exists (the answer says what is missing otherwise). */
/** #1155: which criteria of the edited tickets still restate a decided finding. */
export function useRestatedCheck(number: number) {
  const repo = useRepoId()
  return useMutation<RestatedCheck, Error, FinishRequest>({ mutationFn: (body) => api.checkDesignRestated(repo, number, body) })
}

/** #1416: what Finish would refuse for the tickets on screen, asked of the server a moment after the last edit (the same checks
 * Finish runs, so the count is what it would refuse). `pending`: the answer is for an older list, or is on its way. `failed`:
 * the check could not run (Finish then still checks by itself). The key sits under the brief: a decision or a carried finding
 * (here or in another tab) asks again. */
export function useSplitCheck(number: number, request: FinishRequest, enabled: boolean) {
  const repo = useRepoId()
  const key = JSON.stringify(request)
  // asked a moment after the last edit; the first time it is asked at once (the list was just drafted)
  const [debounced, setDebounced] = useState(key)
  const [started, setStarted] = useState(false)
  useEffect(() => {
    if (enabled && !started) { setStarted(true); setDebounced(key); return }
    const t = window.setTimeout(() => setDebounced(key), 300)
    return () => window.clearTimeout(t)
  }, [key, enabled, started])
  const settled = started ? debounced : key
  const q = useQuery<SplitCheck, Error>({
    queryKey: qk.designSplitCheck(repo, number, settled),
    queryFn: () => api.checkDesignSplit(repo, number, JSON.parse(settled) as FinishRequest),
    enabled,
    placeholderData: keepPreviousData,
    retry: false,
    gcTime: 30_000,
  })
  return { check: q.data, pending: enabled && !q.isError && (settled !== key || q.isFetching || q.isPlaceholderData), failed: q.isError }
}

export function useFinishDesign(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation<FinishResult, Error, FinishRequest>({
    mutationFn: (body) => api.finishDesign(repo, number, body),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['repo', repo] }),
  })
}

// ---- published demos (docs/design-studio.md, "Published demos") ----------------------------------------------

/** The published versions of the design. Polled while one is publishing or being removed (the merge line moves it on by itself). */
export function usePublished(number: number, enabled = true) {
  const repo = useRepoId()
  return useQuery<PublishedList>({
    queryKey: qk.designPublished(repo, number),
    queryFn: () => api.getPublished(repo, number),
    enabled: enabled && Number.isInteger(number) && number > 0,
    refetchInterval: (q) => (q.state.data?.published.some((p) => p.state === 'publishing' || p.removing) ? 4_000 : false),
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
}

/** What the repo's publish settings come to: `download` disables "Publish to the site". */
export function usePublishSettings(enabled = true) {
  const repo = useRepoId()
  return useQuery<PublishSettingsView>({ queryKey: qk.publishSettings(repo), queryFn: () => api.getPublishSettings(repo), enabled })
}

/** The published demo of `option` / `version` (`v3`), if there is one. */
export function publishedOf(list: PublishedDemo[] | undefined, option: string, version: string): PublishedDemo | undefined {
  return list?.find((p) => p.option === option && `v${p.version}` === version)
}

export function usePublishSite(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ option, version }: { option: string; version: string }) => api.publishDemo(repo, number, option, version),
    onSettled: () => { void qc.invalidateQueries({ queryKey: qk.designPublished(repo, number) }) },
  })
}

/** Download the ZIP of a version: the browser saves it under the name the server gave it. */
export function useDownloadZip(number: number) {
  const repo = useRepoId()
  return useMutation({
    mutationFn: async ({ option, version }: { option: string; version: string }) => {
      const { blob, name } = await api.downloadDemoZip(repo, number, option, version)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = name
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      return name
    },
  })
}

export function useUnpublish(number: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ option, version }: { option: string; version: string }) => api.unpublishDemo(repo, number, option, version.replace(/^v/, '')),
    onSuccess: () => toast.success('Unpublishing: the version leaves the site when the change merges'),
    onError: (e) => toast.error('Could not unpublish', { description: e instanceof Error ? e.message : undefined }),
    onSettled: () => { void qc.invalidateQueries({ queryKey: qk.designPublished(repo, number) }) },
  })
}
