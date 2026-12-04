import { useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { DownloadIcon, LoaderCircleIcon, MoreHorizontalIcon, PlusIcon, RotateCwIcon, SearchIcon, TriangleAlertIcon } from 'lucide-react'
import { toast } from 'sonner'
import { WorkflowGlyph } from '@/components/workflow-glyph'
import { SiteHeader } from '@/components/site-header'
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { WorkflowSummary } from '@/lib/api/types'
import { useRepoId, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { requestDeactivate, useWorkflowActivation } from './activation'
import { conflictReason, isActive, useTypeMap, useWorkflows } from './hooks'
import { useImportWorkflowDialog } from './ImportWorkflowDialog'
import { openNewWorkflow } from './NewWorkflowDialog'
import { WorkflowCard } from './WorkflowCard'
import { usePageTitle } from '@/hooks/use-page-title'

const SEARCH_THRESHOLD = 6

function CardSkeletons() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true" aria-label="Loading workflows">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex min-h-40 flex-col gap-3 rounded-xl border bg-card p-4">
          <div className="flex items-center gap-3">
            <Skeleton className="size-9 rounded-md" />
            <div className="flex-1 space-y-1.5"><Skeleton className="h-4 w-2/5" /><Skeleton className="h-3 w-1/4" /></div>
          </div>
          <div className="space-y-2"><Skeleton className="h-3.5 w-full" /><Skeleton className="h-3.5 w-3/4" /></div>
          <Skeleton className="mt-auto h-5 w-1/2" />
        </div>
      ))}
    </div>
  )
}

function EmptyState() {
  return (
    <div data-testid="workflows-empty" className="flex flex-col items-center rounded-2xl border border-dashed bg-card/40 px-6 py-14 text-center sm:py-20">
      <WorkflowGlyph className="mb-6 max-w-full" />
      <h2 className="text-lg font-semibold tracking-tight">Create your first workflow</h2>
      <p className="mt-1.5 max-w-sm text-sm text-balance text-muted-foreground">
        A workflow is a graph every issue flows through: agents do the work, checks decide what happens next. Each active workflow gets its own board.
      </p>
      <div className="mt-6 flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
        <Button size="lg" className="h-10 px-4 max-md:h-11" data-testid="empty-template" onClick={() => openNewWorkflow({ type: 'dev', source: 'template', name: 'Development', description: 'Plan, code, check and review GitHub issues' })}>
          Start from template
        </Button>
        <Button size="lg" variant="outline" className="h-10 px-4 max-md:h-11" onClick={() => openNewWorkflow({ source: 'empty' })}>
          Blank workflow
        </Button>
        <Button size="lg" variant="ghost" className="h-10 px-4 max-md:h-11" onClick={() => useImportWorkflowDialog.getState().open()}>
          <DownloadIcon /> Import from another repo…
        </Button>
      </div>
    </div>
  )
}

export default function WorkflowsPage() {
  usePageTitle(['Workflows', useOptionalRepoId()])
  const qc = useQueryClient()
  const repo = useRepoId()
  const types = useTypeMap()
  const { activate, pending } = useWorkflowActivation(repo)
  const { data, isPending, isError, error, refetch, isFetching } = useWorkflows()
  const [query, setQuery] = useState('')
  const [typeFilter, setTypeFilter] = useState<string | null>(null)
  const [toDelete, setToDelete] = useState<WorkflowSummary | null>(null)

  const del = useMutation({
    mutationFn: (id: string) => api.deleteWorkflow(repo, id),
    onSuccess: (_, id) => {
      void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
      void qc.invalidateQueries({ queryKey: qk.repos })
      qc.removeQueries({ queryKey: qk.workflow(repo, id) })
      toast.success(`Deleted ${toDelete?.meta.name ?? id}`)
      setToDelete(null)
    },
    onError: (e: Error) => {
      const reason = conflictReason(e)
      toast.error(
        reason === 'workflow_active' ? 'Deactivate the workflow first' : reason === 'workflow_claimed' ? 'It still has claimed issues' : 'Could not delete workflow',
        { description: reason ? e.message : e.message },
      )
      void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
      setToDelete(null)
    },
  })

  const list = useMemo(() => data ?? [], [data])
  const count = list.length
  const typeIds = useMemo(() => [...new Set(list.map((w) => w.meta.type))], [list])
  const q = query.trim().toLowerCase()
  const shown = list.filter(
    (w) => (!typeFilter || w.meta.type === typeFilter) && (!q || w.meta.name.toLowerCase().includes(q) || w.meta.description.toLowerCase().includes(q) || w.meta.id.includes(q)),
  )
  const activeCount = list.filter(isActive).length

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
        <div className="mb-6 flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold tracking-tight">
              Workflows
              {data && <span className="ml-2 text-lg font-normal text-muted-foreground tabular-nums">{count}</span>}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">Versioned graphs that turn issues into shipped work. Each active workflow has its own board.</p>
            {data && count > 0 && (
              <p data-testid="active-workflows-line" className="mt-2 flex items-center gap-2 text-sm">
                <span aria-hidden className={cn('size-2 shrink-0 rounded-full', activeCount ? 'bg-status-ok' : 'bg-status-warn')} />
                {activeCount ? (
                  <span><strong className="font-semibold tabular-nums">{activeCount}</strong> active</span>
                ) : (
                  <span className="text-muted-foreground">No active workflow: issues won’t run.</span>
                )}
              </p>
            )}
          </div>
          <div className="flex items-center gap-2 max-sm:w-full">
            {count > SEARCH_THRESHOLD && (
              <div className="relative max-sm:flex-1">
                <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Filter workflows"
                  aria-label="Filter workflows"
                  className="h-9 pl-8 max-md:h-11 sm:w-56"
                />
              </div>
            )}
            <Button data-testid="new-workflow-button" className="h-9 px-3 max-md:h-11" onClick={() => openNewWorkflow({ type: typeFilter ?? undefined })}>
              <PlusIcon /> New workflow
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger render={<Button variant="outline" size="icon" aria-label="More workflow actions" data-testid="workflows-menu" className="size-9 max-md:size-11" />}>
                <MoreHorizontalIcon />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-60 max-md:[&_[data-slot=dropdown-menu-item]]:min-h-11">
                <DropdownMenuItem data-testid="import-workflow-menu-item" onClick={() => useImportWorkflowDialog.getState().open()}>
                  <DownloadIcon /> Import from another repo…
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>

        {typeIds.length > 1 && (
          <div role="group" aria-label="Filter by type" data-testid="type-filter" className="-mx-4 mb-5 flex gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 sm:pb-0">
            <button
              type="button"
              aria-pressed={typeFilter === null}
              data-testid="type-chip-all"
              onClick={() => setTypeFilter(null)}
              className={cn('inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-sm font-medium ring-1 ring-inset transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11', typeFilter === null ? 'bg-foreground text-background ring-foreground' : 'text-muted-foreground ring-border hover:bg-muted')}
            >
              All <span className="tabular-nums opacity-70">{count}</span>
            </button>
            {typeIds.map((t) => {
              const on = typeFilter === t
              return (
                <button
                  key={t}
                  type="button"
                  aria-pressed={on}
                  data-testid={`type-chip-${t}`}
                  onClick={() => setTypeFilter(on ? null : t)}
                  className={cn('inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-sm font-medium ring-1 ring-inset transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11', on ? 'bg-foreground text-background ring-foreground' : 'text-foreground/80 ring-border hover:bg-muted')}
                >
                  <WorkflowTypeIcon type={types.get(t)} className={cn(on && 'text-background dark:text-background')} />
                  {types.get(t)?.name ?? t}
                  <span className="tabular-nums opacity-70">{list.filter((w) => w.meta.type === t).length}</span>
                </button>
              )
            })}
          </div>
        )}

        {isPending ? (
          <CardSkeletons />
        ) : isError ? (
          <div role="alert" className="flex flex-col items-center rounded-2xl border bg-card px-6 py-14 text-center" data-testid="workflows-error">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive"><TriangleAlertIcon className="size-5" /></div>
            <h2 className="text-base font-semibold">Couldn’t load workflows</h2>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">
              {(error as Error)?.message || 'The server did not respond.'} Check that the mifal server is running, then try again.
            </p>
            <Button variant="outline" className="mt-5 max-md:h-11" onClick={() => refetch()} disabled={isFetching}>
              <RotateCwIcon className={isFetching ? 'animate-spin' : ''} /> Retry
            </Button>
          </div>
        ) : count === 0 ? (
          <EmptyState />
        ) : shown.length === 0 ? (
          <p className="rounded-xl border border-dashed py-12 text-center text-sm text-muted-foreground">
            No workflows match{q ? <> “{query}”</> : ' this type'}.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" data-testid="workflow-grid">
            {shown.map((w) => (
              <WorkflowCard
                key={w.meta.id}
                workflow={w}
                type={types.get(w.meta.type)}
                activating={pending !== null}
                onActivate={(x) => void activate(x)}
                onDeactivate={(x) => requestDeactivate(repo, x)}
                onDelete={setToDelete}
              />
            ))}
          </div>
        )}
      </main>

      <AlertDialog open={toDelete !== null} onOpenChange={(o) => !o && !del.isPending && setToDelete(null)}>
        <AlertDialogContent data-testid="delete-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {toDelete?.meta.name}?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently removes the workflow, all its versions and any unpublished draft. This can’t be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={del.isPending}>Cancel</AlertDialogCancel>
            <Button variant="destructive" data-testid="confirm-delete" disabled={del.isPending} onClick={() => toDelete && del.mutate(toDelete.meta.id)}>
              {del.isPending && <LoaderCircleIcon className="animate-spin" />} Delete workflow
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
