import { useEffect, useMemo, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { ReactFlowProvider } from '@xyflow/react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, FileQuestion, RefreshCw } from 'lucide-react'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api, HttpError, qk } from '@/lib/api/client'
import type { WorkflowDetail } from '@/lib/api/types'
import { repoPath, useRepoId, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useEditorCommands } from './commands'
import { Canvas } from './canvas/Canvas'
import { useEditorHotkeys } from './hotkeys'
import { InspectorBody } from './inspector/Inspector'
import { diffGraphs } from './lib/diff'
import { EditorStoreContext, ViewContext, useEditor, useView, type ViewState } from './lib/context'
import { useIsMobile, useMediaQuery } from './lib/hooks'
import { useEditorUi } from './lib/ui-store'
import { AddNodeFab, AddNodeSheet, ConnectSheet, InspectorDrawer, NodeActionSheet } from './mobile/MobileSheets'
import { createEditorStore } from './model/store'
import { EditorDialogs } from './panels/Dialogs'
import { ViewBanner } from './panels/ViewBanner'
import { ChatAside, ChatDrawer } from './panels/ChatPanel'
import { Palette } from './panels/Palette'
import { ShortcutsDialog } from './panels/ShortcutsDialog'
import { TopBar } from './panels/TopBar'
import { ValidationPanel } from './panels/ValidationPanel'
import { PersistenceProvider, latestGraph, usePersistence } from './persistence'
import { usePageTitle } from '@/hooks/use-page-title'

export default function EditorPage() {
  usePageTitle(['Workflow editor', useOptionalRepoId()])
  const { id } = useParams<{ id: string }>()
  if (!id) return <NotFoundState id="" />
  return <EditorLoader key={id} id={id} />
}

function EditorLoader({ id }: { id: string }) {
  const repo = useRepoId()
  const q = useQuery({
    queryKey: qk.workflow(repo, id),
    queryFn: () => api.getWorkflow(repo, id),
    // the open editor owns its content; only an explicit invalidation (publish, activate, meta) refreshes the detail
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
  if (q.isPending) return <LoadingState />
  if (q.isError) {
    if (q.error instanceof HttpError && q.error.status === 404) return <NotFoundState id={id} />
    return <ErrorState message={q.error instanceof Error ? q.error.message : 'Unknown error'} onRetry={() => void q.refetch()} />
  }
  return <EditorSession id={id} detail={q.data} />
}

function EditorSession({ id, detail }: { id: string; detail: WorkflowDetail }) {
  const [store] = useState(() => {
    // edit the draft, else the latest version, else a fresh Start → End
    const base = latestGraph(detail)
    const s = createEditorStore(detail.draft ?? base)
    s.getState().markSaved(base) // "dirty" = differs from the latest published version
    return s
  })
  useEffect(() => {
    useEditorUi.getState().reset()
    return () => useEditorUi.getState().reset()
  }, [])
  return (
    <EditorStoreContext.Provider value={store}>
      <TooltipProvider delay={300}>
        <PersistenceProvider id={id} detail={detail}>
          <EditorBody />
        </PersistenceProvider>
      </TooltipProvider>
    </EditorStoreContext.Provider>
  )
}

/** The draft canvas, or a published version open read-only (`?v=N`). */
function EditorBody() {
  const p = usePersistence()
  if (p.viewing != null) return <VersionView key={p.viewing} n={p.viewing} />
  return (
    <ReactFlowProvider>
      <EditorLayout />
    </ReactFlowProvider>
  )
}

function VersionView({ n }: { n: number }) {
  const p = usePersistence()
  const [params, setParams] = useSearchParams()
  const q = useQuery({
    queryKey: qk.workflowVersion(p.repo, p.id, n),
    queryFn: () => api.getWorkflowVersion(p.repo, p.id, n),
    staleTime: Infinity, // versions are immutable
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
  const baseVersion = p.activeVersion != null && p.activeVersion !== n ? p.activeVersion : null
  const compareOn = baseVersion != null && params.get('compare') === '1'
  const base = useQuery({
    queryKey: qk.workflowVersion(p.repo, p.id, baseVersion ?? 0),
    queryFn: () => api.getWorkflowVersion(p.repo, p.id, baseVersion!),
    staleTime: Infinity,
    enabled: compareOn,
  })

  const [store, setStore] = useState<ReturnType<typeof createEditorStore> | null>(null)
  const graph = q.data?.graph
  useEffect(() => {
    if (!graph) return
    const s = createEditorStore(graph, Date.now, { readOnly: true })
    setStore(s)
    useEditorUi.getState().reset()
    return () => { setStore(null); useEditorUi.getState().reset() }
  }, [graph])

  const diff = useMemo(() => (compareOn && graph && base.data ? diffGraphs(base.data.graph, graph) : null), [compareOn, graph, base.data])
  const view = useMemo<ViewState>(
    () => ({
      readOnly: true,
      version: n,
      diff,
      compare: {
        baseVersion,
        on: compareOn,
        loading: compareOn && base.isPending,
        toggle: () =>
          setParams((cur) => {
            const next = new URLSearchParams(cur)
            if (next.get('compare') === '1') next.delete('compare')
            else next.set('compare', '1')
            return next
          }, { replace: true }),
      },
    }),
    [n, diff, baseVersion, compareOn, base.isPending, setParams],
  )

  if (q.isError) {
    return q.error instanceof HttpError && q.error.status === 404
      ? <VersionMissing n={n} />
      : <ErrorState message={q.error instanceof Error ? q.error.message : 'Unknown error'} onRetry={() => void q.refetch()} />
  }
  if (!store) return <LoadingState />
  return (
    <EditorStoreContext.Provider value={store}>
      <ViewContext.Provider value={view}>
        <ReactFlowProvider>
          <EditorLayout />
        </ReactFlowProvider>
      </ViewContext.Provider>
    </EditorStoreContext.Provider>
  )
}

function EditorLayout() {
  useEditorHotkeys()
  useEditorCommands()
  const nodeCount = useEditor((s) => s.graph.nodes.length)
  const isMobile = useIsMobile()
  const { readOnly, version } = useView()
  const chatOpen = useEditorUi((s) => s.chatOpen)
  // Beside the canvas only where there is room for palette, canvas, chat and inspector; a bottom sheet below xl.
  const chatSheet = useMediaQuery('(max-width: 1279px)')
  return (
    <div
      className="flex h-dvh min-h-0 flex-col overflow-hidden bg-background"
      data-testid="editor-root"
      data-node-count={nodeCount}
      data-readonly={readOnly || undefined}
      data-viewing={version ?? undefined}
    >
      <TopBar />
      <ViewBanner />
      <div className="flex min-h-0 flex-1">
        {!isMobile && !readOnly && <Palette />}
        <main className="relative min-w-0 flex-1">
          <Canvas />
          <ValidationPanel />
          {!readOnly && <AddNodeFab />}
        </main>
        {!chatSheet && !readOnly && chatOpen && <ChatAside />}
        {!isMobile && (
          <aside data-testid="inspector" aria-label="Inspector" className="w-72 shrink-0 overflow-y-auto border-l bg-background p-4 lg:w-80">
            <InspectorBody />
          </aside>
        )}
      </div>
      {!readOnly && (
        <>
          <AddNodeSheet />
          <NodeActionSheet />
          <ConnectSheet />
        </>
      )}
      <InspectorDrawer />
      {chatSheet && !readOnly && <ChatDrawer />}
      <ShortcutsDialog />
      <EditorDialogs />
    </div>
  )
}

/* ---------------- states ---------------- */

function LoadingState() {
  return (
    <div className="flex h-dvh flex-col bg-background" data-testid="editor-loading" aria-busy="true" aria-label="Loading graph">
      <div className="flex h-14 items-center gap-3 border-b px-3 md:h-12">
        <Skeleton className="size-8" />
        <Skeleton className="h-4 w-40" />
        <div className="flex-1" />
        <Skeleton className="h-8 w-20" />
        <Skeleton className="size-8" />
      </div>
      <div className="flex min-h-0 flex-1">
        <div className="hidden w-60 flex-col gap-2 border-r p-3 md:flex">
          {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16 w-full rounded-xl" />)}
        </div>
        <div className="relative flex-1">
          <Skeleton className="absolute top-24 left-12 h-24 w-56 rounded-xl" />
          <Skeleton className="absolute top-48 left-[22rem] h-24 w-56 rounded-xl max-md:left-24" />
          <Skeleton className="absolute top-24 left-[40rem] hidden h-24 w-56 rounded-xl md:block" />
        </div>
        <div className="hidden w-80 flex-col gap-4 border-l p-4 md:flex">
          <Skeleton className="h-8 w-32" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-20 w-full" />
        </div>
      </div>
    </div>
  )
}

function StateShell({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <div className="grid h-dvh place-items-center bg-background p-6">
      <div className="max-w-sm text-center">
        <div className="mx-auto mb-4 grid size-12 place-items-center rounded-2xl bg-muted text-muted-foreground">{icon}</div>
        <h1 className="text-lg font-semibold">{title}</h1>
        <div className="mt-1.5 text-sm text-muted-foreground">{children}</div>
      </div>
    </div>
  )
}

function NotFoundState({ id }: { id: string }) {
  const repo = useRepoId()
  return (
    <StateShell icon={<FileQuestion className="size-6" />} title="Workflow not found">
      <div data-testid="editor-not-found">
        <p>{id ? <>There is no workflow <span className="font-mono text-foreground">{id}</span> in this project.</> : 'This workflow does not exist.'}</p>
        <Link to={repoPath(repo, '/workflows')} className={cn(buttonVariants({ variant: 'default' }), 'mt-5 h-10 px-4 md:h-8')}>
          <ArrowLeft /> Back to workflows
        </Link>
      </div>
    </StateShell>
  )
}

function VersionMissing({ n }: { n: number }) {
  const p = usePersistence()
  return (
    <StateShell icon={<FileQuestion className="size-6" />} title={`Version ${n} not found`}>
      <div data-testid="version-not-found">
        <p>This workflow has no v{n}.</p>
        <Button onClick={p.backToDraft} className="mt-5 h-10 px-4 md:h-8"><ArrowLeft /> Back to draft</Button>
      </div>
    </StateShell>
  )
}

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  const repo = useRepoId()
  return (
    <StateShell icon={<AlertTriangle className="size-6" />} title="Could not load this workflow">
      <div data-testid="editor-error">
        <p>{message}</p>
        <div className="mt-5 flex justify-center gap-2">
          <Button onClick={onRetry} className="h-10 px-4 md:h-8"><RefreshCw /> Try again</Button>
          <Link to={repoPath(repo, '/workflows')} className={cn(buttonVariants({ variant: 'outline' }), 'h-10 px-4 md:h-8')}>Back to workflows</Link>
        </div>
      </div>
    </StateShell>
  )
}
