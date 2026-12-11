import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { UNSAFE_DataRouterContext, useBlocker, useNavigate, useSearchParams } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { UpdateWorkflowRequest, ValidationIssue, WorkflowDetail, WorkflowGraph, WorkflowMeta } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { useEditor, useEditorStoreApi } from './lib/context'
import { parseActivationError } from './lib/activation-error'
import { useIssues } from './lib/queries'
import { starterGraph } from './model/starter'
import { countIssues } from './model/validation'

export type SaveStatus = 'saved' | 'saving' | 'draft' | 'dirty' | 'error' | 'offline'

export const STATUS_TEXT: Record<SaveStatus, string> = {
  saved: 'No changes',
  saving: 'Saving draft…',
  draft: 'Draft saved',
  dirty: 'Unsaved changes',
  error: 'Draft not saved',
  offline: 'Offline',
}

export interface ActivationFailure {
  version: number
  detail: string
  issues: ValidationIssue[]
}

export type PublishResult =
  | { ok: true }
  | { ok: false; detail: string; issues: ValidationIssue[] }

export interface Persistence {
  repo: string
  id: string
  meta: WorkflowMeta
  detail: WorkflowDetail
  status: SaveStatus
  statusText: string
  /** when the current draft reached the server (epoch ms), for "Draft saved 3s ago" */
  draftAt: number | null
  /** the canvas differs from the latest published version */
  dirty: boolean
  /** there is unpublished work: an autosaved draft on the server, or unsaved edits */
  hasDraft: boolean
  hasErrors: boolean
  latestVersion: number | null
  activeVersion: number | null
  /** the number the next publish will get */
  nextVersion: number
  /** `?v=N` while viewing an old version, else null */
  viewing: number | null
  openVersion: (n: number) => void
  backToDraft: () => void
  // publish
  publishOpen: boolean
  setPublishOpen: (v: boolean) => void
  /** Publish… (⌘S): opens the dialog */
  requestPublish: () => void
  publish: (opts: { note: string; activate: boolean }) => Promise<PublishResult>
  // draft
  discardChanges: () => Promise<void>
  confirmDiscardOpen: boolean
  setConfirmDiscardOpen: (v: boolean) => void
  // versions
  activateVersion: (n: number) => Promise<boolean>
  activating: boolean
  activationFailure: ActivationFailure | null
  closeActivationFailure: () => void
  /** Restore vN into the draft; confirms first when a draft exists */
  requestRestore: (n: number) => void
  restoreTarget: number | null
  cancelRestore: () => void
  confirmRestore: () => Promise<void>
  restoring: boolean
  // meta (not versioned)
  detailsOpen: boolean
  setDetailsOpen: (v: boolean) => void
  saveMeta: (patch: UpdateWorkflowRequest) => Promise<{ ok: true } | { ok: false; error: string }>
  /** navigate with the guard (only blocks while an autosave is in flight or failed) */
  go: (to: string) => void
  leave: { proceed: () => void; cancel: () => void } | null
}

const Ctx = createContext<Persistence | null>(null)
export const usePersistence = () => {
  const v = useContext(Ctx)
  if (!v) throw new Error('usePersistence outside provider')
  return v
}

const DRAFT_DEBOUNCE_MS = 800

/** The graph a workflow's editor starts from, and the baseline "unpublished changes" are measured against. */
export const latestGraph = (d: WorkflowDetail): WorkflowGraph => d.latest ?? starterGraph()

export function draftUrl(repo: string, id: string) {
  return `/api/repos/${encodeURIComponent(repo)}/workflows/${encodeURIComponent(id)}/draft`
}

export function PersistenceProvider({ id, detail, children }: { id: string; detail: WorkflowDetail; children: ReactNode }) {
  const store = useEditorStoreApi()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const repo = useRepoId()
  const dirty = useEditor((s) => s.dirty)
  const rev = useEditor((s) => s.rev)
  const { issues } = useIssues()
  const hasErrors = countIssues(issues).errors > 0

  const viewingRaw = Number(params.get('v'))
  const viewing = Number.isInteger(viewingRaw) && viewingRaw > 0 ? viewingRaw : null

  const detailRef = useRef(detail)
  detailRef.current = detail
  const [serverDraft, setServerDraft] = useState(!!detail.draft)
  const serverDraftRef = useRef(serverDraft)
  serverDraftRef.current = serverDraft
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [draftRev, setDraftRev] = useState<number | null>(detail.draft ? 0 : null)
  const [draftAt, setDraftAt] = useState<number | null>(null)
  const [online, setOnline] = useState(() => (typeof navigator === 'undefined' ? true : navigator.onLine))
  const [publishOpen, setPublishOpen] = useState(false)
  const [confirmDiscardOpen, setConfirmDiscardOpen] = useState(false)
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [activating, setActivating] = useState(false)
  const [activationFailure, setActivationFailure] = useState<ActivationFailure | null>(null)
  const [restoreTarget, setRestoreTarget] = useState<number | null>(null)
  const [restoring, setRestoring] = useState(false)
  const [leave, setLeave] = useState<Persistence['leave']>(null)
  const bypassGuard = useRef(false)
  const inDataRouter = !!useContext(UNSAFE_DataRouterContext)
  /** the autosave request in flight, so publish/discard never race it */
  const inflight = useRef<Promise<void> | null>(null)
  const cancelTimer = useRef<() => void>(() => {})

  useEffect(() => {
    const on = () => setOnline(true)
    const off = () => setOnline(false)
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    return () => {
      window.removeEventListener('online', on)
      window.removeEventListener('offline', off)
    }
  }, [])

  // ---- autosave the draft (800ms debounce) ----
  useEffect(() => {
    let timer: number | undefined
    const flush = () => {
      timer = undefined
      const run = async () => {
        const s = store.getState()
        if (!s.dirty) {
          if (serverDraftRef.current) {
            serverDraftRef.current = false
            setServerDraft(false)
            await api.discardWorkflowDraft(repo, id).catch(() => {})
          }
          return
        }
        const at = s.rev
        setBusy(true)
        try {
          await api.saveWorkflowDraft(repo, id, s.graph)
          serverDraftRef.current = true
          setServerDraft(true)
          setDraftRev(at)
          setDraftAt(Date.now())
          setFailed(false)
        } catch {
          setFailed(true)
        } finally {
          setBusy(false)
        }
      }
      const p = run().finally(() => {
        if (inflight.current === p) inflight.current = null
      })
      inflight.current = p
    }
    const unsub = store.subscribe((s, prev) => {
      if (s.rev === prev.rev) return
      window.clearTimeout(timer)
      timer = window.setTimeout(flush, DRAFT_DEBOUNCE_MS)
    })
    cancelTimer.current = () => {
      window.clearTimeout(timer)
      timer = undefined
    }
    return () => {
      unsub()
      // leaving with an edit still waiting for its debounce: send it now
      if (timer !== undefined && store.getState().dirty) beaconDraft(repo, id, store.getState().graph)
      window.clearTimeout(timer)
    }
  }, [store, repo, id])

  // ---- best-effort draft flush when the tab goes away ----
  useEffect(() => {
    const onPageHide = () => {
      const s = store.getState()
      if (s.dirty) beaconDraft(repo, id, s.graph)
    }
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (guardRef.current && !bypassGuard.current) {
        e.preventDefault()
        e.returnValue = ''
      }
    }
    window.addEventListener('pagehide', onPageHide)
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => {
      window.removeEventListener('pagehide', onPageHide)
      window.removeEventListener('beforeunload', onBeforeUnload)
    }
  }, [store, repo, id])

  const status: SaveStatus = busy
    ? 'saving'
    : !online
      ? 'offline'
      : failed
        ? 'error'
        : !dirty && !serverDraft
          ? 'saved'
          : dirty && draftRev !== rev
            ? 'dirty'
            : 'draft'

  /** Leaving is only a problem while the draft has not reached the server: in flight, or failed. */
  const guard = status === 'saving' || status === 'error'
  const guardRef = useRef(guard)
  guardRef.current = guard

  // Fallback guard for in-app link clicks when not under a data router (no useBlocker there).
  useEffect(() => {
    if (inDataRouter) return
    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
      if (!guardRef.current || bypassGuard.current) return
      const a = (e.target as HTMLElement | null)?.closest?.('a[href]') as HTMLAnchorElement | null
      if (!a || (a.target && a.target !== '_self') || a.hasAttribute('download')) return
      const url = new URL(a.href, window.location.href)
      if (url.origin !== window.location.origin || url.pathname === window.location.pathname) return
      e.preventDefault()
      e.stopPropagation()
      setLeave({
        proceed: () => {
          bypassGuard.current = true
          setLeave(null)
          navigate(url.pathname + url.search + url.hash)
        },
        cancel: () => setLeave(null),
      })
    }
    document.addEventListener('click', onClick, true)
    return () => document.removeEventListener('click', onClick, true)
  }, [navigate, inDataRouter])

  const go = useCallback(
    (to: string) => {
      if (guardRef.current && !bypassGuard.current) {
        setLeave({
          proceed: () => {
            bypassGuard.current = true
            setLeave(null)
            navigate(to)
          },
          cancel: () => setLeave(null),
        })
      } else navigate(to)
    },
    [navigate],
  )

  const openVersion = useCallback(
    (n: number) => {
      setParams((p) => {
        const next = new URLSearchParams(p)
        next.set('v', String(n))
        next.delete('compare')
        return next
      })
    },
    [setParams],
  )
  const backToDraft = useCallback(() => {
    setParams((p) => {
      const next = new URLSearchParams(p)
      next.delete('v')
      next.delete('compare')
      return next
    })
  }, [setParams])

  const syncDetail = useCallback(
    (d: WorkflowDetail) => {
      qc.setQueryData(qk.workflow(repo, id), d)
      void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
    },
    [qc, repo, id],
  )

  const requestPublish = useCallback(() => setPublishOpen(true), [])

  const publish = useCallback(
    async ({ note, activate }: { note: string; activate: boolean }): Promise<PublishResult> => {
      cancelTimer.current()
      await inflight.current
      const snapshot = store.getState().graph
      try {
        const res = await api.publishWorkflow(repo, id, { graph: snapshot, note: note.trim() || null, activate })
        store.getState().markSaved(snapshot)
        serverDraftRef.current = false
        setServerDraft(false)
        setDraftRev(null)
        setFailed(false)
        syncDetail(res)
        setPublishOpen(false)
        const v = res.latest_version
        toast.success(`Published v${v}${activate ? ' (active)' : ''}`)
        return { ok: true }
      } catch (e) {
        const parsed = parseActivationError(e)
        if (parsed) return { ok: false, ...parsed }
        return { ok: false, detail: e instanceof Error ? e.message : 'Could not publish.', issues: [] }
      }
    },
    [store, repo, id, syncDetail],
  )

  const discardChanges = useCallback(async () => {
    cancelTimer.current()
    await inflight.current
    try {
      if (serverDraftRef.current) await api.discardWorkflowDraft(repo, id)
    } catch { /* best effort */ }
    serverDraftRef.current = false
    setServerDraft(false)
    const base = latestGraph(detailRef.current)
    store.getState().load(base)
    setDraftRev(null)
    setFailed(false)
    void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
    toast.success(detailRef.current.latest ? `Back to v${detailRef.current.latest_version}` : 'Draft discarded')
  }, [qc, repo, id, store])

  const activateVersion = useCallback(
    async (n: number) => {
      setActivating(true)
      try {
        const res = await api.setActiveVersion(repo, id, { version: n })
        syncDetail(res)
        void qc.invalidateQueries({ queryKey: qk.runtime(repo) })
        toast.success(`v${n} is now active`)
        return true
      } catch (e) {
        const parsed = parseActivationError(e)
        if (parsed) setActivationFailure({ version: n, ...parsed })
        else toast.error('Could not activate', { description: e instanceof Error ? e.message : undefined })
        return false
      } finally {
        setActivating(false)
      }
    },
    [repo, id, qc, syncDetail],
  )

  const doRestore = useCallback(
    async (n: number) => {
      setRestoring(true)
      cancelTimer.current()
      await inflight.current
      try {
        const res = await api.restoreWorkflowVersion(repo, id, n)
        syncDetail(res)
        store.getState().replaceGraph(res.draft ?? latestGraph(res))
        serverDraftRef.current = true
        setServerDraft(true)
        setDraftRev(store.getState().rev)
        setFailed(false)
        setRestoreTarget(null)
        backToDraft()
        toast.success(`Restored v${n} to the draft`)
      } catch (e) {
        toast.error('Could not restore', { description: e instanceof Error ? e.message : undefined })
      } finally {
        setRestoring(false)
      }
    },
    [repo, id, store, syncDetail, backToDraft],
  )

  const hasDraft = serverDraft || dirty
  const requestRestore = useCallback(
    (n: number) => {
      if (hasDraft) setRestoreTarget(n)
      else void doRestore(n)
    },
    [hasDraft, doRestore],
  )

  const saveMeta = useCallback(
    async (patch: UpdateWorkflowRequest) => {
      try {
        const res = await api.updateWorkflow(repo, id, patch)
        syncDetail(res)
        if (patch.backlog !== undefined) void qc.invalidateQueries({ queryKey: qk.workflowBoard(repo, id) })
        toast.success('Workflow details saved')
        return { ok: true as const }
      } catch (e) {
        return { ok: false as const, error: e instanceof Error ? e.message : 'Could not save.' }
      }
    },
    [repo, id, syncDetail, qc],
  )

  const value = useMemo<Persistence>(
    () => ({
      repo, id, meta: detail.meta, detail, status, statusText: STATUS_TEXT[status], draftAt, dirty, hasDraft, hasErrors,
      latestVersion: detail.latest_version, activeVersion: detail.meta.active_version,
      nextVersion: (detail.versions.length ? detail.versions[detail.versions.length - 1].version : 0) + 1,
      viewing, openVersion, backToDraft,
      publishOpen, setPublishOpen, requestPublish, publish,
      discardChanges, confirmDiscardOpen, setConfirmDiscardOpen,
      activateVersion, activating, activationFailure, closeActivationFailure: () => setActivationFailure(null),
      requestRestore, restoreTarget, cancelRestore: () => setRestoreTarget(null),
      confirmRestore: async () => { if (restoreTarget != null) await doRestore(restoreTarget) },
      restoring,
      detailsOpen, setDetailsOpen, saveMeta, go, leave,
    }),
    [repo, id, detail, status, draftAt, dirty, hasDraft, hasErrors, viewing, openVersion, backToDraft, publishOpen, requestPublish, publish,
      discardChanges, confirmDiscardOpen, activateVersion, activating, activationFailure, requestRestore, restoreTarget, doRestore,
      restoring, detailsOpen, saveMeta, go, leave],
  )

  return (
    <Ctx.Provider value={value}>
      {children}
      {inDataRouter && <RouterBlocker guard={guard} bypass={bypassGuard} setLeave={setLeave} />}
    </Ctx.Provider>
  )
}

function beaconDraft(repo: string, id: string, graph: WorkflowGraph) {
  try {
    fetch(draftUrl(repo, id), {
      method: 'PUT',
      keepalive: true,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(graph),
    }).catch(() => {})
  } catch { /* ignore */ }
}

/** Intercepts router navigations (links, command palette) while a draft save is in flight or failed. */
function RouterBlocker({ guard, bypass, setLeave }: {
  guard: boolean
  bypass: React.RefObject<boolean>
  setLeave: (v: Persistence['leave']) => void
}) {
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) => guard && !bypass.current && currentLocation.pathname !== nextLocation.pathname,
  )
  useEffect(() => {
    if (blocker.state === 'blocked') {
      setLeave({
        proceed: () => {
          setLeave(null)
          blocker.proceed()
        },
        cancel: () => {
          setLeave(null)
          blocker.reset()
        },
      })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [blocker.state])
  return null
}
