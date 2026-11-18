import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { UNSAFE_DataRouterContext, useBlocker, useNavigate } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import { FACTORY_NAME_RE, type Factory, type FactoryDetail } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { useEditor, useEditorStoreApi } from './lib/context'
import { useIssues } from './lib/queries'
import { countIssues } from './model/validation'

export type SaveStatus = 'saved' | 'saving' | 'draft' | 'dirty' | 'error' | 'offline'

export const STATUS_TEXT: Record<SaveStatus, string> = {
  saved: 'Saved',
  saving: 'Saving…',
  draft: 'Draft saved',
  dirty: 'Unsaved changes',
  error: 'Save failed',
  offline: 'Offline',
}

export interface Persistence {
  name: string
  status: SaveStatus
  statusText: string
  /** when the current draft reached the server (epoch ms), for "Draft saved 3s ago" */
  draftAt: number | null
  dirty: boolean
  hasErrors: boolean
  save: (opts?: { force?: boolean }) => Promise<boolean>
  /** copies the current content under a new name and opens it */
  saveAs: (newName: string) => Promise<{ ok: true } | { ok: false; error: string }>
  discardChanges: () => Promise<void>
  deleteFactory: () => Promise<void>
  /** navigate with the unsaved-changes guard */
  go: (to: string) => void
  // dialogs
  confirmSaveOpen: boolean
  setConfirmSaveOpen: (v: boolean) => void
  saveAsOpen: 'saveas' | 'duplicate' | null
  setSaveAsOpen: (v: 'saveas' | 'duplicate' | null) => void
  confirmDiscardOpen: boolean
  setConfirmDiscardOpen: (v: boolean) => void
  confirmDeleteOpen: boolean
  setConfirmDeleteOpen: (v: boolean) => void
  leave: { proceed: () => void; cancel: () => void } | null
  // draft banner
  banner: { at: string } | null
  restoreDraft: () => void
  dismissDraft: () => Promise<void>
}

const Ctx = createContext<Persistence | null>(null)
export const usePersistence = () => {
  const v = useContext(Ctx)
  if (!v) throw new Error('usePersistence outside provider')
  return v
}

const DRAFT_DEBOUNCE_MS = 800

export function PersistenceProvider({ name, detail, children }: { name: string; detail: FactoryDetail; children: ReactNode }) {
  const store = useEditorStoreApi()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const repo = useRepoId()
  const dirty = useEditor((s) => s.dirty)
  const rev = useEditor((s) => s.rev)
  const { issues } = useIssues()
  const hasErrors = countIssues(issues).errors > 0

  const draftIsNewer =
    !!detail.draft &&
    !!detail.draft_updated_at &&
    Date.parse(detail.draft_updated_at) > Date.parse(detail.updated_at) &&
    JSON.stringify({ ...detail.draft, name }) !== JSON.stringify({ ...detail.factory, name })
  const [banner, setBanner] = useState<{ at: string } | null>(draftIsNewer ? { at: detail.draft_updated_at! } : null)
  const bannerRef = useRef(banner)
  bannerRef.current = banner

  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [draftRev, setDraftRev] = useState<number | null>(null)
  const [draftAt, setDraftAt] = useState<number | null>(null)
  const hasServerDraft = useRef(!!detail.draft)
  const [online, setOnline] = useState(() => (typeof navigator === 'undefined' ? true : navigator.onLine))
  const [confirmSaveOpen, setConfirmSaveOpen] = useState(false)
  const [saveAsOpen, setSaveAsOpen] = useState<'saveas' | 'duplicate' | null>(null)
  const [confirmDiscardOpen, setConfirmDiscardOpen] = useState(false)
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false)
  const [leave, setLeave] = useState<Persistence['leave']>(null)
  const bypassGuard = useRef(false)
  const inDataRouter = !!useContext(UNSAFE_DataRouterContext)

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

  // ---- autosave draft (800ms debounce) ----
  useEffect(() => {
    let timer: number | undefined
    const flush = async () => {
      const s = store.getState()
      if (bannerRef.current) return
      if (!s.dirty) {
        if (hasServerDraft.current) {
          hasServerDraft.current = false
          api.discardDraft(repo, name).catch(() => {})
        }
        return
      }
      const at = s.rev
      try {
        await api.saveDraft(repo, name, { ...s.factory, name })
        hasServerDraft.current = true
        setDraftRev(at)
        setDraftAt(Date.now())
        setFailed(false)
      } catch {
        setFailed(true)
      }
    }
    const unsub = store.subscribe((s, prev) => {
      if (s.rev === prev.rev) return
      window.clearTimeout(timer)
      timer = window.setTimeout(flush, DRAFT_DEBOUNCE_MS)
    })
    return () => {
      unsub()
      window.clearTimeout(timer)
    }
  }, [store, repo, name])

  // ---- best-effort draft flush when the tab goes away ----
  useEffect(() => {
    const onPageHide = () => {
      const s = store.getState()
      if (!s.dirty || bannerRef.current) return
      try {
        fetch(`/api/repos/${encodeURIComponent(repo)}/factories/${encodeURIComponent(name)}/draft`, {
          method: 'PUT',
          keepalive: true,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...s.factory, name }),
        }).catch(() => {})
      } catch { /* ignore */ }
    }
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (store.getState().dirty && !bypassGuard.current) {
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
  }, [store, repo, name])

  // Fallback guard for in-app link clicks when not under a data router (no useBlocker there).
  useEffect(() => {
    if (inDataRouter) return
    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
      if (!store.getState().dirty || bypassGuard.current) return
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
  }, [store, navigate, inDataRouter])

  const status: SaveStatus = busy
    ? 'saving'
    : !online
      ? 'offline'
      : failed
        ? 'error'
        : !dirty
          ? 'saved'
          : draftRev === rev
            ? 'draft'
            : 'dirty'

  const doSave = useCallback(async () => {
    const snapshot: Factory = { ...store.getState().factory, name }
    setBusy(true)
    try {
      const res = await api.saveFactory(repo, name, snapshot)
      store.getState().markSaved(snapshot)
      hasServerDraft.current = false
      setFailed(false)
      setBanner(null)
      qc.setQueryData(qk.factory(repo, name), res)
      void qc.invalidateQueries({ queryKey: qk.factories(repo) })
      toast.success('Saved')
      return true
    } catch (e) {
      setFailed(true)
      toast.error(`Could not save: ${e instanceof Error ? e.message : 'unknown error'}`)
      return false
    } finally {
      setBusy(false)
    }
  }, [store, repo, name, qc])

  const save = useCallback(
    async (opts?: { force?: boolean }) => {
      if (busy) return false
      if (!opts?.force && hasErrors) {
        setConfirmSaveOpen(true)
        return false
      }
      return doSave()
    },
    [busy, hasErrors, doSave],
  )

  const go = useCallback(
    (to: string) => {
      if (store.getState().dirty && !bypassGuard.current) {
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
    [store, navigate],
  )

  const saveAs = useCallback(
    async (newName: string) => {
      const n = newName.trim()
      if (!FACTORY_NAME_RE.test(n)) {
        return { ok: false as const, error: 'Use letters, numbers, dots, dashes or underscores (max 64, starting with a letter or number).' }
      }
      try {
        await api.createFactory(repo, { name: n, source: 'content', factory: { ...store.getState().factory, name: n } })
        void qc.invalidateQueries({ queryKey: qk.factories(repo) })
        toast.success(`Saved as ${n}`)
        bypassGuard.current = true
        navigate(repoPath(repo, `/f/${encodeURIComponent(n)}`))
        return { ok: true as const }
      } catch (e) {
        if (e instanceof HttpError && e.status === 409) return { ok: false as const, error: `A factory named “${n}” already exists.` }
        return { ok: false as const, error: e instanceof Error ? e.message : 'Could not save.' }
      }
    },
    [store, qc, navigate, repo],
  )

  const discardChanges = useCallback(async () => {
    const saved = (qc.getQueryData<FactoryDetail>(qk.factory(repo, name)) ?? detail).factory
    try {
      if (hasServerDraft.current || detail.draft) await api.discardDraft(repo, name)
    } catch { /* best effort */ }
    hasServerDraft.current = false
    store.getState().load({ ...saved, name })
    setDraftRev(null)
    setBanner(null)
    toast.success('Reverted to the saved version')
  }, [qc, repo, name, detail, store])

  const deleteFactory = useCallback(async () => {
    try {
      await api.deleteFactory(repo, name)
      void qc.invalidateQueries({ queryKey: qk.factories(repo) })
      qc.removeQueries({ queryKey: qk.factory(repo, name) })
      toast.success(`Deleted ${name}`)
      bypassGuard.current = true
      navigate(repoPath(repo, '/factories'))
    } catch (e) {
      toast.error(`Could not delete: ${e instanceof Error ? e.message : 'unknown error'}`)
    }
  }, [repo, name, qc, navigate])

  const restoreDraft = useCallback(() => {
    if (!detail.draft) return
    store.getState().replaceFactory({ ...detail.draft, name })
    hasServerDraft.current = true
    setBanner(null)
  }, [detail.draft, store, name])

  const dismissDraft = useCallback(async () => {
    try {
      await api.discardDraft(repo, name)
    } catch { /* ignore */ }
    hasServerDraft.current = false
    setBanner(null)
  }, [repo, name])

  const value = useMemo<Persistence>(
    () => ({
      name, status, statusText: STATUS_TEXT[status], draftAt, dirty, hasErrors, save, saveAs, discardChanges, deleteFactory, go,
      confirmSaveOpen, setConfirmSaveOpen, saveAsOpen, setSaveAsOpen, confirmDiscardOpen, setConfirmDiscardOpen,
      confirmDeleteOpen, setConfirmDeleteOpen, leave, banner, restoreDraft, dismissDraft,
    }),
    [name, status, draftAt, dirty, hasErrors, save, saveAs, discardChanges, deleteFactory, go, confirmSaveOpen, saveAsOpen, confirmDiscardOpen, confirmDeleteOpen, leave, banner, restoreDraft, dismissDraft],
  )

  return (
    <Ctx.Provider value={value}>
      {children}
      {inDataRouter && <RouterBlocker dirty={dirty} bypass={bypassGuard} setLeave={setLeave} />}
    </Ctx.Provider>
  )
}

/** Intercepts router navigations (links, command palette) when a data router is in use. */
function RouterBlocker({ dirty, bypass, setLeave }: {
  dirty: boolean
  bypass: React.RefObject<boolean>
  setLeave: (v: Persistence['leave']) => void
}) {
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) => dirty && !bypass.current && currentLocation.pathname !== nextLocation.pathname,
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
