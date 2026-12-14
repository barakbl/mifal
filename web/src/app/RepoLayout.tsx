// Layout for every `/r/:repo/*` route: resolves the repo, shows the "not found" / "folder missing" pages, and records
// the repo as the last-used one. Also the legacy (pre-multi-repo) redirects.
import { Hint } from '@/components/hint'
import { Fragment, useEffect } from 'react'
import { FolderSearchIcon, LayoutGridIcon, RotateCwIcon, SearchXIcon, Trash2Icon, TriangleAlertIcon } from 'lucide-react'
import { Link, Navigate, Outlet, useLocation, useNavigate, useParams } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useRelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import { api } from '@/lib/api/client'
import type { RepoSummary } from '@/lib/api/types'
import { isActive, legacyWorkflowId, useWorkflows } from '@/features/workflows/hooks'
import { getLastWorkflow, repoPath, useRepoId, useRepos, workflowBoardPath } from '@/lib/repo'
import { cn } from '@/lib/utils'

/** The phrase of the server's old-layout refusal (`old_layout_problem` in server/src/mifal/old_layout.py): the page is chosen by it. */
export const OLD_LAYOUT_MARKER = 'can no longer migrate it'

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto flex max-w-md flex-col items-center px-6 py-20 text-center sm:py-24">{children}</main>
    </div>
  )
}

function StateIcon({ children, tone = 'muted' }: { children: React.ReactNode; tone?: 'muted' | 'warn' | 'fail' }) {
  return (
    <div
      aria-hidden
      className={cn(
        'mb-5 grid size-12 place-items-center rounded-full',
        tone === 'muted' && 'bg-muted text-muted-foreground',
        tone === 'warn' && 'bg-status-warn/12 text-status-warn-text',
        tone === 'fail' && 'bg-destructive/10 text-destructive',
      )}
    >
      {children}
    </div>
  )
}

export function RepoNotFound({ id }: { id: string }) {
  return (
    <Shell>
      <div data-testid="repo-not-found" className="flex flex-col items-center">
        <StateIcon><SearchXIcon className="size-6" /></StateIcon>
        <h1 className="text-xl font-semibold tracking-tight">Repo not found</h1>
        <p className="mt-1.5 text-sm text-balance text-muted-foreground">
          No repo with the id <span className="font-mono text-foreground">{id}</span> is registered with mifal. It may have been
          removed or renamed.
        </p>
        <div className="mt-6 flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
          <Link to="/" className={cn(buttonVariants(), 'max-md:h-11')}>
            <LayoutGridIcon /> See all repos
          </Link>
        </div>
      </div>
    </Shell>
  )
}

export function RepoMissing({ repo }: { repo: RepoSummary }) {
  const navigate = useNavigate()
  const why = repo.state === 'not_git' ? 'The folder is no longer a git repository.' : 'The folder is gone or can’t be read.'
  // the server's refusal of an old .mifal layout (server/src/mifal/old_layout.py): the folder is fine, so say that
  if (repo.state_detail?.includes(OLD_LAYOUT_MARKER)) {
    return (
      <Shell>
        <div data-testid="repo-old-layout" className="flex w-full flex-col items-center">
          <StateIcon tone="warn"><TriangleAlertIcon className="size-6" /></StateIcon>
          <h1 className="text-xl font-semibold tracking-tight">This repo uses an old layout</h1>
          <p className="mt-1.5 text-sm text-balance break-words text-muted-foreground">{repo.state_detail}</p>
          <p className="mt-3 max-w-full rounded-lg bg-muted px-3 py-2 font-mono text-xs break-all text-muted-foreground">{repo.path}</p>
          <div className="mt-6 flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
            <Link to="/" className={cn(buttonVariants({ variant: 'outline' }), 'max-md:h-11')}>All repos</Link>
          </div>
        </div>
      </Shell>
    )
  }
  return (
    <Shell>
      <div data-testid="repo-missing" className="flex w-full flex-col items-center">
        <StateIcon tone="warn"><FolderSearchIcon className="size-6" /></StateIcon>
        <h1 className="text-xl font-semibold tracking-tight">Repo folder missing</h1>
        <p className="mt-1.5 text-sm text-balance text-muted-foreground">
          {repo.name} points at a folder mifal can’t use right now. {why} Nothing runs for this repo until it is back.
        </p>
        {/* e.g. "could not be opened: …" (a broken .mifal/config.yaml); the plain cases are said above */}
        {repo.state_detail && !/no longer (exists|a git repository)$/.test(repo.state_detail) && (
          <p className="mt-2 text-sm text-balance break-words text-muted-foreground" data-testid="repo-missing-detail">{repo.state_detail}</p>
        )}
        <p className="mt-3 max-w-full rounded-lg bg-muted px-3 py-2 font-mono text-xs break-all text-muted-foreground"><Hint text={repo.state_detail ?? undefined}>
          {repo.path}
        </Hint></p>
        <div className="mt-6 flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
          <Button className="max-md:h-11" onClick={() => useRelocateRepoDialog.getState().open(repo.id)} data-testid="repo-relocate">
            <FolderSearchIcon /> Relocate…
          </Button>
          <Button variant="outline" className="max-md:h-11" onClick={() => navigate('/settings')} data-testid="repo-remove">
            <Trash2Icon /> Remove
          </Button>
          <Link to="/" className={cn(buttonVariants({ variant: 'ghost' }), 'max-md:h-11')}>All repos</Link>
        </div>
        <p className="mt-4 text-xs text-muted-foreground">Remove only unregisters the repo; its files are never touched.</p>
      </div>
    </Shell>
  )
}

function RepoLoading() {
  return (
    <div className="min-h-dvh" aria-busy="true" aria-label="Loading repo">
      <SiteHeader />
      <main className="mx-auto max-w-6xl space-y-4 px-4 py-8 sm:px-6">
        <Skeleton className="h-7 w-48" />
        <Skeleton className="h-40 w-full" />
      </main>
    </div>
  )
}

function RepoLoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <Shell>
      <div role="alert" className="flex flex-col items-center">
        <StateIcon tone="fail"><TriangleAlertIcon className="size-6" /></StateIcon>
        <h1 className="text-xl font-semibold tracking-tight">Couldn’t load your repos</h1>
        <p className="mt-1.5 text-sm text-balance text-muted-foreground">{message || 'The server did not respond.'} Check that mifal is running, then try again.</p>
        <Button variant="outline" className="mt-6 max-md:h-11" onClick={onRetry}><RotateCwIcon /> Retry</Button>
      </div>
    </Shell>
  )
}

export function RepoLayout() {
  const repo = useRepoId()
  const { data, isPending, isError, error, refetch } = useRepos()
  const found = data?.repos.find((r) => r.id === repo)

  // remember the repo for the legacy redirects and the next visit (fire-and-forget)
  const known = !!found
  useEffect(() => {
    if (known) api.setLastRepo(repo).catch(() => {})
  }, [repo, known])

  if (isPending) return <RepoLoading />
  if (isError && !data) return <RepoLoadError message={error instanceof Error ? error.message : ''} onRetry={() => void refetch()} />
  if (!found) return <RepoNotFound id={repo} />
  if (found.state !== 'ok') return <RepoMissing repo={found} />
  // keyed by repo: switching repos remounts the page, so no local state (open sheet, filters, half-typed form)
  // leaks from one repo into another
  return <Fragment key={repo}><Outlet /></Fragment>
}

/** Legacy `/factories`, `/f/:name`, `/runs/:t/:s`: same page in the last-used repo, else the overview. */
export function LegacyRedirect({ to }: { to: (p: Record<string, string | undefined>) => string }) {
  const params = useParams()
  const { search } = useLocation()
  const { data, isPending } = useRepos()
  if (isPending) return <div className="min-h-dvh bg-background" aria-busy="true" aria-label="Redirecting" />
  const last = data?.repos.find((r) => r.id === data.last_repo)?.id
  return <Navigate replace to={last ? repoPath(last, to(params)) + search : '/'} />
}

/**
 * `/r/:repo`: the board of the last-used active workflow (remembered per repo in this browser), else the first
 * active one, else the Workflows page (nothing to show a board for yet).
 */
export function RepoIndexRedirect() {
  const repo = useRepoId()
  const { search } = useLocation()
  const { data, isPending, isError, refetch } = useWorkflows()
  if (isPending) return <RepoLoading />
  if (isError) return <RepoLoadError message="Couldn’t load the workflows." onRetry={() => void refetch()} />
  const active = data.filter(isActive)
  const last = getLastWorkflow(repo)
  const target = active.find((w) => w.meta.id === last) ?? active[0]
  // ?issue=/?run= (deep links from ⌘K and run pages) ride along to the board
  return <Navigate replace to={target ? workflowBoardPath(repo, target.meta.id) + search : repoPath(repo, '/workflows')} />
}

/** Legacy `/r/:repo/factories` and `/r/:repo/f/:name` (an old factory name maps to its workflow id). */
export function LegacyWorkflowRedirect() {
  const repo = useRepoId()
  const { name } = useParams()
  const { search } = useLocation()
  return <Navigate replace to={repoPath(repo, name ? `/workflows/${encodeURIComponent(legacyWorkflowId(name))}` : '/workflows') + search} />
}
