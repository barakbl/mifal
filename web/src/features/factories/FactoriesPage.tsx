import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'
import { DownloadIcon, MoreHorizontalIcon, PlusIcon, RotateCwIcon, SearchIcon, TriangleAlertIcon } from 'lucide-react'
import { toast } from 'sonner'
import { FactoryGlyph } from '@/components/factory-glyph'
import { SiteHeader } from '@/components/site-header'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { FactoryCard } from './FactoryCard'
import { ActivationIssuesDialog, useActivateFactory, useRuntimeStatus } from './activation'
import { ImportFactoryDialog, useImportFactoryDialog } from './ImportFactoryDialog'
import { openNewFactory } from './NewFactoryDialog'

const SEARCH_THRESHOLD = 6

function CardSkeletons() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true" aria-label="Loading factories">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex min-h-36 flex-col gap-3 rounded-xl border bg-card p-4">
          <Skeleton className="h-5 w-2/5" />
          <div className="space-y-2">
            <Skeleton className="h-3.5 w-full" />
            <Skeleton className="h-3.5 w-3/4" />
          </div>
          <Skeleton className="mt-auto h-3.5 w-1/2" />
        </div>
      ))}
    </div>
  )
}

function EmptyState() {
  return (
    <div
      data-testid="factories-empty"
      className="flex flex-col items-center rounded-2xl border border-dashed bg-card/40 px-6 py-14 text-center sm:py-20"
    >
      <FactoryGlyph className="mb-6 max-w-full" />
      <h2 className="text-lg font-semibold tracking-tight">Build your first factory</h2>
      <p className="mt-1.5 max-w-sm text-sm text-balance text-muted-foreground">
        A factory is a graph that every issue flows through: agents do the work, checks decide what happens next.
      </p>
      <div className="mt-6 flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
        <Button size="lg" className="h-10 px-4 max-md:h-11" onClick={() => openNewFactory({ source: 'template', name: 'default' })}>
          Start from template
        </Button>
        <Button size="lg" variant="outline" className="h-10 px-4 max-md:h-11" onClick={() => openNewFactory({ source: 'empty' })}>
          Blank factory
        </Button>
        <Button size="lg" variant="ghost" className="h-10 px-4 max-md:h-11" onClick={() => useImportFactoryDialog.getState().open()}>
          <DownloadIcon /> Import from another repo…
        </Button>
      </div>
    </div>
  )
}

export default function FactoriesPage() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const repo = useRepoId()
  const runtime = useRuntimeStatus()
  const { activate, pending: activating } = useActivateFactory()
  const activeName = runtime.data?.active_factory ?? null
  const [query, setQuery] = useState('')
  const [toDelete, setToDelete] = useState<string | null>(null)
  const { data, isPending, isError, error, refetch, isFetching } = useQuery({
    queryKey: qk.factories(repo),
    queryFn: () => api.listFactories(repo),
  })

  const del = useMutation({
    mutationFn: (name: string) => api.deleteFactory(repo, name),
    onSuccess: (_, name) => {
      qc.invalidateQueries({ queryKey: qk.factories(repo) })
      qc.removeQueries({ queryKey: qk.factory(repo, name) })
      toast.success(`Deleted ${name}`)
      setToDelete(null)
    },
    onError: (e: Error) => {
      toast.error('Could not delete factory', { description: e.message })
      setToDelete(null)
    },
  })

  const count = data?.length ?? 0
  const q = query.trim().toLowerCase()
  const shown = (data ?? [])
    .filter((f) => !q || f.name.toLowerCase().includes(q) || f.description.toLowerCase().includes(q))
    // the active factory first; the rest keep the server's order (sort is stable)
    .sort((a, b) => Number(b.name === activeName) - Number(a.name === activeName))

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
        <div className="mb-6 flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
          <div className="min-w-0">
            <h1 className="text-2xl font-semibold tracking-tight">
              Factories
              {data && <span className="ml-2 text-lg font-normal text-muted-foreground tabular-nums">{count}</span>}
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">Graphs that turn an issue into shipped work.</p>
            {runtime.data && (
              <p data-testid="active-factory-line" className="mt-2 flex items-center gap-2 text-sm">
                <span
                  aria-hidden
                  className={cn('size-2 shrink-0 rounded-full', activeName ? 'bg-status-ok' : 'bg-status-warn')}
                />
                {activeName ? (
                  <span>
                    Active factory: <strong className="font-mono font-semibold">{activeName}</strong>
                  </span>
                ) : (
                  <span className="text-muted-foreground">No active factory: issues won’t run.</span>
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
                  placeholder="Filter factories"
                  aria-label="Filter factories"
                  className="h-9 pl-8 max-md:h-11 sm:w-56"
                />
              </div>
            )}
            <Button data-testid="new-factory-button" className="h-9 px-3 max-md:h-11" onClick={() => openNewFactory()}>
              <PlusIcon /> New factory
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger
                render={
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label="More factory actions"
                    data-testid="factories-menu"
                    className="size-9 max-md:size-11"
                  />
                }
              >
                <MoreHorizontalIcon />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-60 max-md:[&_[data-slot=dropdown-menu-item]]:min-h-11">
                <DropdownMenuItem data-testid="import-factory-menu-item" onClick={() => useImportFactoryDialog.getState().open()}>
                  <DownloadIcon /> Import from another repo…
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>

        {isPending ? (
          <CardSkeletons />
        ) : isError ? (
          <div role="alert" className="flex flex-col items-center rounded-2xl border bg-card px-6 py-14 text-center">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive">
              <TriangleAlertIcon className="size-5" />
            </div>
            <h2 className="text-base font-semibold">Couldn’t load factories</h2>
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
            No factories match “{query}”.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {shown.map((f) => (
              <FactoryCard
                key={f.name}
                factory={f}
                active={f.name === activeName}
                activating={activating !== null}
                onDelete={setToDelete}
                onActivate={(n) => void activate(n)}
              />
            ))}
          </div>
        )}
      </main>

      <ActivationIssuesDialog onOpenEditor={(n) => navigate(repoPath(repo, `/f/${encodeURIComponent(n)}`))} />

      <ImportFactoryDialog />

      <AlertDialog open={toDelete !== null} onOpenChange={(o) => !o && setToDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {toDelete}?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently removes the factory and any unsaved draft. This can’t be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              data-testid="confirm-delete"
              disabled={del.isPending}
              onClick={() => toDelete && del.mutate(toDelete)}
            >
              Delete factory
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
